"""Checks the last load run (tools/load/results/summary.json) against the database.

Standard library only. Waits for the processor to drain the topic, then, with the read-only role
`verify_ro`, compares the rows of the run with the points the ingestion accepted and looks for
stops with more than one alert. Exit code 1 if anything does not add up (RF-51, RNF-04).
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUMMARY = Path(os.environ.get("SUMMARY_FILE", ROOT / "tools/load/results/summary.json"))
PASSWORD_FILE = ROOT / "secrets/verify_ro_password"
ENV_FILE = ROOT / ".env"
COMPOSE_FILE = ROOT / "infra/docker-compose.yml"
CONSUMER_GROUP = "processor"
LAG_TIMEOUT_S = 120
LAG_POLL_S = 2
COMMAND_TIMEOUT_S = 60

# One row per check: the run's rows, and the stops of the run with more than one alert of the same
# type. UNIQUE (alert_type, stop_id) in fleet.alerts is the real guarantee; this query is defence in
# depth that would catch the constraint being dropped or bypassed.
QUERY = """
SELECT count(*) FROM telemetry.telemetry_points WHERE received_at >= :'started_at';
SELECT count(*) FROM (
    SELECT alert_type, stop_id FROM fleet.alerts
    WHERE triggered_at >= :'started_at'
    GROUP BY alert_type, stop_id HAVING count(*) > 1
) AS repeated;
"""


def compose_command(*args: str) -> list[str]:
    command = ["docker", "compose"]
    if ENV_FILE.exists():
        command += ["--env-file", str(ENV_FILE)]
    return command + ["-f", str(COMPOSE_FILE), *args]


def run(command: list[str], env: dict[str, str] | None = None, stdin: str | None = None) -> str:
    result = subprocess.run(
        command,
        input=stdin,
        env=env,
        capture_output=True,
        text=True,
        timeout=COMMAND_TIMEOUT_S,
        check=False,
    )
    if result.returncode != 0:
        # stderr of these tools carries no secrets: the password only travels in the environment.
        raise RuntimeError(f"{command[0]} {command[1]} failed: {result.stderr.strip()}")
    return result.stdout


def total_lag() -> int | None:
    """Lag summed over the partitions of the group, or None if the group has no lag column yet."""
    output = run(
        compose_command(
            "exec", "-T", "kafka", "/opt/kafka/bin/kafka-consumer-groups.sh",
            "--bootstrap-server", "localhost:9092", "--describe", "--group", CONSUMER_GROUP,
        )
    )
    lines = [line.split() for line in output.splitlines() if line.strip()]
    header = next((cells for cells in lines if "LAG" in cells), None)
    if header is None:
        return None
    column = header.index("LAG")
    lags = [
        int(cells[column])
        for cells in lines
        if len(cells) > column and cells[column].isdigit()
    ]
    return sum(lags) if lags else None


def wait_for_drain() -> int:
    """Returns the remaining lag: 0 once drained, otherwise the last value seen at the timeout."""
    deadline = time.monotonic() + LAG_TIMEOUT_S
    lag = None
    while True:
        try:
            lag = total_lag()
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            print(f"lag check failed, retrying: {error}", file=sys.stderr)
        if lag == 0 or time.monotonic() >= deadline:
            return -1 if lag is None else lag
        time.sleep(LAG_POLL_S)


def query_database(started_at: str) -> tuple[int, int]:
    password = PASSWORD_FILE.read_text().strip()
    env = {**os.environ, "PGPASSWORD": password}  # never on the command line
    output = run(
        compose_command(
            "exec", "-T", "-e", "PGPASSWORD", "db",
            "psql", "-h", "127.0.0.1", "-U", "verify_ro", "-d", "fleet",
            "-v", "ON_ERROR_STOP=1", "-v", f"started_at={started_at}",
            "-X", "-A", "-t", "-f", "-",
        ),
        env=env,
        stdin=QUERY,
    )
    rows, repeated = (int(line) for line in output.split())
    return rows, repeated


def main() -> int:
    summary = json.loads(SUMMARY.read_text())
    started_at = datetime.fromisoformat(summary["started_at"].replace("Z", "+00:00")).isoformat()
    accepted = summary["points_accepted"]
    server_errors = summary["server_errors"]

    lag = wait_for_drain()
    rows, repeated = query_database(started_at)

    checks = [
        ("processor lag", "0", str(lag) if lag >= 0 else "unknown", lag == 0),
        ("rows since run start", str(accepted), str(rows), rows == accepted),
        ("stops with more than one alert", "0", str(repeated), repeated == 0),
        ("5xx responses", "0", str(server_errors), server_errors == 0),
    ]
    print(f"{'check':<34}{'expected':>10}{'got':>10}  result")
    for name, expected, got, ok in checks:
        print(f"{name:<34}{expected:>10}{got:>10}  {'ok' if ok else 'FAIL'}")
    return 0 if all(ok for *_, ok in checks) else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
        # Missing summary or password file, unexpected tool output, or a hung command: a clear
        # message and exit code 1 instead of a traceback. Messages never carry the password.
        print(f"verify-load could not run: {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(1)
