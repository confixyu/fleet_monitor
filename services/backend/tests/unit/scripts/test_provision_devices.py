"""Device provisioning: the issued token, refusal of unknown devices and the ignored token file."""

import importlib.util
import json
import stat
import subprocess  # noqa: S404 - runs `git check-ignore` on fixed arguments
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fleet.shared.security import DeviceTokenVerifier, InvalidDeviceToken
from tests.support.tokens import generate_key, private_pem, public_pem

BACKEND_DIR = Path(__file__).resolve().parents[3]
REPOSITORY_ROOT = BACKEND_DIR.parents[1]
SCRIPT = BACKEND_DIR / "scripts" / "provision_devices.py"
ISSUER = "fleet-monitor"
AUDIENCE = "fleet-ingestion"
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("provision_devices", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


provision = _load_script()


class FakeCatalog:
    """In-memory device catalog: maps each active device to its vehicle."""

    def __init__(self, devices: dict[uuid.UUID, uuid.UUID]) -> None:
        self._devices = devices

    def vehicle_of(self, device_id: uuid.UUID) -> uuid.UUID | None:
        return self._devices.get(device_id)

    def active_devices(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        return sorted(self._devices.items())


DEVICE_A, VEHICLE_A = uuid.uuid4(), uuid.uuid4()
DEVICE_B, VEHICLE_B = uuid.uuid4(), uuid.uuid4()


@pytest.fixture
def key() -> Ed25519PrivateKey:
    return generate_key()


@pytest.fixture
def provisioner(key: Ed25519PrivateKey) -> object:
    return provision.Provisioner(
        catalog=FakeCatalog({DEVICE_A: VEHICLE_A, DEVICE_B: VEHICLE_B}),
        private_key_pem=private_pem(key),
        issuer=ISSUER,
        ttl=timedelta(days=30),
    )


def test_issued_token_carries_the_device_claims_and_the_configured_ttl(
    provisioner: Any, key: Ed25519PrivateKey
) -> None:
    token = provisioner.issue(DEVICE_A, VEHICLE_A, now=NOW)

    claims = jwt.decode(
        token,
        public_pem(key),
        algorithms=["EdDSA"],
        audience=AUDIENCE,
        issuer=ISSUER,
        options={"verify_exp": False},
    )
    assert claims["sub"] == str(DEVICE_A)
    assert claims["vid"] == str(VEHICLE_A)
    assert claims["exp"] - claims["iat"] == timedelta(days=30).total_seconds()


def test_issued_token_is_accepted_by_the_ingestion_verifier(
    provisioner: Any, key: Ed25519PrivateKey
) -> None:
    token = provisioner.issue(DEVICE_A, VEHICLE_A)

    verifier = DeviceTokenVerifier(public_pem(key), issuer=ISSUER, audience=AUDIENCE)
    identity = verifier.verify(token)

    assert (identity.device_id, identity.vehicle_id) == (DEVICE_A, VEHICLE_A)


def test_token_signed_with_another_key_is_rejected_by_the_verifier(
    provisioner: Any,
) -> None:
    token = provisioner.issue(DEVICE_A, VEHICLE_A)

    verifier = DeviceTokenVerifier(public_pem(generate_key()), issuer=ISSUER, audience=AUDIENCE)
    with pytest.raises(InvalidDeviceToken):
        verifier.verify(token)


def test_unknown_device_gets_no_token(provisioner: Any) -> None:
    with pytest.raises(provision.ProvisioningError, match="not registered"):
        provisioner.issue(uuid.uuid4(), VEHICLE_A)


def test_device_of_another_vehicle_gets_no_token(provisioner: Any) -> None:
    with pytest.raises(provision.ProvisioningError, match="does not belong"):
        provisioner.issue(DEVICE_A, VEHICLE_B)


def test_bulk_writes_one_token_per_device_with_owner_only_directory_access(
    provisioner: Any, tmp_path: Path
) -> None:
    target = tmp_path / "tokens.json"

    count = provision.write_bulk(provisioner, target)

    entries = json.loads(target.read_text(encoding="utf-8"))
    assert count == len(entries) == 2
    assert {(e["device_id"], e["vehicle_id"]) for e in entries} == {
        (str(DEVICE_A), str(VEHICLE_A)),
        (str(DEVICE_B), str(VEHICLE_B)),
    }
    assert all(e["token"].count(".") == 2 for e in entries)
    assert not stat.S_IWOTH & target.stat().st_mode


def test_bulk_overwrites_a_previous_file(provisioner: Any, tmp_path: Path) -> None:
    target = tmp_path / "tokens.json"
    target.write_text("stale" * 1000, encoding="utf-8")

    provision.write_bulk(provisioner, target)

    assert isinstance(json.loads(target.read_text(encoding="utf-8")), list)


@pytest.mark.parametrize(
    "path", ["secrets/k6-device-tokens.json", "tools/load/results/summary.json"]
)
def test_generated_files_are_ignored_by_git(path: str) -> None:
    result = subprocess.run(  # noqa: S603 - fixed arguments, no shell
        ["git", "check-ignore", "--quiet", path],  # noqa: S607 - git from PATH
        cwd=REPOSITORY_ROOT,
        check=False,
    )

    assert result.returncode == 0, f"{path} is not ignored by git"


# --- R15 -------------------------------------------------------------------------------------


def test_output_inside_the_secrets_directory_is_accepted(tmp_path: Path) -> None:
    secrets = tmp_path / "secrets"
    secrets.mkdir()

    resolved = provision.ensure_inside_secrets(secrets / "tokens.json", secrets)

    assert resolved == (secrets / "tokens.json").resolve()


@pytest.mark.parametrize("relative", ["../outside.json", "sub/../../outside.json", "/etc/x.json"])
def test_output_outside_the_secrets_directory_is_refused(tmp_path: Path, relative: str) -> None:
    secrets = tmp_path / "secrets"
    secrets.mkdir()

    with pytest.raises(provision.ProvisioningError, match="secrets"):
        provision.ensure_inside_secrets(secrets / relative, secrets)


def test_output_through_a_symlink_that_escapes_secrets_is_refused(tmp_path: Path) -> None:
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    (secrets / "link").symlink_to(tmp_path, target_is_directory=True)

    with pytest.raises(provision.ProvisioningError, match="secrets"):
        provision.ensure_inside_secrets(secrets / "link" / "tokens.json", secrets)


def test_bulk_with_an_output_outside_secrets_fails_before_touching_anything(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "stolen.json"

    status = provision.main(["bulk", "--output", str(target)], environ={})

    assert status == 1
    assert "secrets" in capsys.readouterr().err
    assert not target.exists()


def test_simulator_tokens_last_one_day_by_default() -> None:
    assert provision.resolve_ttl("bulk", {}, None) == timedelta(days=1)
    # The long-lived setting of device tokens must not leak into the simulator tokens.
    assert provision.resolve_ttl("bulk", {"DEVICE_TOKEN_TTL_DAYS": "90"}, None) == timedelta(days=1)


def test_single_device_token_uses_the_configured_ttl_with_a_default_of_30_days() -> None:
    assert provision.resolve_ttl("device", {}, None) == timedelta(days=30)
    assert provision.resolve_ttl("device", {"DEVICE_TOKEN_TTL_DAYS": "7"}, None) == timedelta(
        days=7
    )


def test_the_ttl_has_a_ceiling_of_90_days() -> None:
    assert provision.resolve_ttl("device", {"DEVICE_TOKEN_TTL_DAYS": "90"}, None) == timedelta(
        days=90
    )
    with pytest.raises(provision.ProvisioningError, match="90"):
        provision.resolve_ttl("device", {"DEVICE_TOKEN_TTL_DAYS": "91"}, None)
    with pytest.raises(provision.ProvisioningError, match="90"):
        provision.resolve_ttl("bulk", {}, 365)


@pytest.mark.parametrize("value", ["0", "-1", "abc", ""])
def test_a_nonsensical_ttl_is_refused(value: str) -> None:
    with pytest.raises(provision.ProvisioningError, match="DEVICE_TOKEN_TTL_DAYS"):
        provision.resolve_ttl("device", {"DEVICE_TOKEN_TTL_DAYS": value}, None)
