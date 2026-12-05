#!/usr/bin/env bash
# Abuse cases of the local environment, run against the system that `make up` started.
#   D4 / I4  every published port is bound to 127.0.0.1
#   I3       ingestion has no database credentials; no container holds the device private key
#   I1       no own service runs as root
#   R3       the unauthenticated Kafka debug listener is closed unless `make up-debug` opened it
#   topics   telemetry.raw.v1 is as specified and publishing to an unknown topic fails
# Usage: make up && tests/system/test_local_environment.sh
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PROJECT="${COMPOSE_PROJECT_NAME:-fleet-monitor}"
BIND_ADDRESS="${INGESTION_BIND:-127.0.0.1}"
PRIVATE_KEY="$ROOT/secrets/device_signing_private.pem"
SESSION_PRIVATE_KEY="$ROOT/secrets/session_signing_private.pem"
BACKEND_IMAGE="fleet-monitor/backend:local"
MIGRATOR_IMAGE="fleet-monitor/migrator:local"
KAFKA_TOOLS="/opt/kafka/bin"
failures=0

pass() { printf 'PASS  %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; failures=$((failures + 1)); }
check() { # check <description> <command...>
  local description="$1"; shift
  if "$@" >/dev/null 2>&1; then pass "$description"; else fail "$description"; fi
}
container() { # container <service> -> container id (running or exited)
  docker ps -aq --filter "label=com.docker.compose.project=$PROJECT" \
    --filter "label=com.docker.compose.service=$1" | head -n 1
}
running_containers() {
  docker ps -q --filter "label=com.docker.compose.project=$PROJECT"
}

[ -n "$(running_containers)" ] || { echo "no running containers: run 'make up' first" >&2; exit 2; }
[ -f "$PRIVATE_KEY" ] || { echo "missing $PRIVATE_KEY: run 'make keys' first" >&2; exit 2; }

echo "== D4 / I4: published ports"
published=0
for id in $(docker ps -aq --filter "label=com.docker.compose.project=$PROJECT"); do
  name="$(docker inspect -f '{{.Name}}' "$id")"
  service="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "$id")"
  expected="127.0.0.1"
  # Only ingestion may leave 127.0.0.1, and only through INGESTION_BIND (physical phone).
  [ "$service" = "ingestion" ] && expected="$BIND_ADDRESS"
  hosts="$(docker inspect -f '{{range $p, $b := .NetworkSettings.Ports}}{{range $b}}{{.HostIp}} {{end}}{{end}}' "$id")"
  for host in $hosts; do
    published=$((published + 1))
    if [ "$host" = "$expected" ]; then pass "$name publishes on $host"; else fail "$name publishes on $host (expected $expected)"; fi
  done
done
[ "$published" -gt 0 ] && pass "ports are published (the check had something to look at)" || fail "no published ports found"

echo "== R3: Kafka debug listener"
KAFKA_HOST_PORT="${KAFKA_PUBLISH_PORT:-29092}"
kafka_id="$(container kafka)"
if docker inspect -f '{{.Config.Env}}' "$kafka_id" | grep -q "DEBUG://"; then
  echo "SKIP  the debug override is loaded (make up-debug): the listener is open on purpose"
else
  [ -z "$(docker inspect -f '{{range $p, $b := .NetworkSettings.Ports}}{{range $b}}x{{end}}{{end}}' "$kafka_id")" ] \
    && pass "kafka publishes no port by default" || fail "kafka publishes a port without the debug override"
  check "kafka does not advertise a DEBUG listener" \
    bash -c "! docker exec $kafka_id env | grep -q 'DEBUG://'"
  if (exec 3<>"/dev/tcp/127.0.0.1/$KAFKA_HOST_PORT") 2>/dev/null; then
    fail "something accepts connections on 127.0.0.1:$KAFKA_HOST_PORT (is it another project?)"
  else
    pass "nothing listens on 127.0.0.1:$KAFKA_HOST_PORT"
  fi
fi

echo "== I3: secrets per container"
ingestion="$(container ingestion)"
processor="$(container processor)"
migrate="$(container db-migrate)"
check "ingestion has no database settings or credentials in its environment" \
  bash -c "! docker exec $ingestion env | grep -E -i '^(DB_|POSTGRES|PROCESSOR_DB|VERIFY_RO)|PASSWORD'"
ingestion_secrets="$(docker exec "$ingestion" ls /run/secrets 2>&1)"
[ "$ingestion_secrets" = "device_signing_public.pem" ] \
  && pass "ingestion mounts only the device public key" \
  || fail "ingestion secrets: $ingestion_secrets"
processor_secrets="$(docker exec "$processor" ls /run/secrets 2>&1)"
[ "$processor_secrets" = "processor_rw_password" ] \
  && pass "processor mounts only its role password" \
  || fail "processor secrets: $processor_secrets"

for key in "$PRIVATE_KEY" "$SESSION_PRIVATE_KEY"; do
  [ -f "$key" ] || continue
  body="$(sed -n '2p' "$key")"
  label="$(basename "$key")"
  for id in $(running_containers); do
    name="$(docker inspect -f '{{.Name}}' "$id")"
    if docker exec "$id" grep -rqsF -- "$body" /run /app /etc /home /opt/kafka/config 2>/dev/null; then
      fail "$name contains $label"
    else
      pass "$name does not contain $label"
    fi
  done
  # Containers that already exited (migrations) are checked by their mounts and environment.
  mounts="$(docker inspect -f '{{range .Mounts}}{{.Source}} {{end}}' "$migrate")"
  case "$mounts" in *"$label"*) fail "db-migrate mounts $label";; *) pass "db-migrate does not mount $label";; esac
done
check "the service image has no scripts/ and no Alembic" \
  bash -c "! docker run --rm --entrypoint sh $BACKEND_IMAGE -c 'ls /app/scripts /app/infra' && docker run --rm --entrypoint python $BACKEND_IMAGE -c 'import alembic' 2>&1 | grep -q ModuleNotFoundError"
check "the service image has no provision_devices.py anywhere" \
  bash -c "[ -z \"\$(docker run --rm --entrypoint find $BACKEND_IMAGE / -name 'provision_devices*' -not -path '/proc/*' 2>/dev/null)\" ]"

echo "== I1: users"
for service in ingestion processor; do
  id="$(container "$service")"
  uid="$(docker exec "$id" id -u 2>&1)"
  if [ "$uid" != "0" ] && [ -n "$uid" ]; then pass "$service runs as uid $uid"; else fail "$service runs as root ($uid)"; fi
  [ "$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' "$id")" = "true" ] \
    && pass "$service has a read-only root filesystem" || fail "$service root filesystem is writable"
done
for image in "$BACKEND_IMAGE" "$MIGRATOR_IMAGE"; do
  user="$(docker inspect -f '{{.Config.User}}' "$image")"
  case "$user" in ""|0|root|0:*|root:*) fail "$image default user is '$user'";; *) pass "$image default user is $user";; esac
done

echo "== Topics"
kafka="$(container kafka)"
description="$(docker exec "$kafka" "$KAFKA_TOOLS/kafka-topics.sh" --bootstrap-server localhost:9092 --describe --topic telemetry.raw.v1 2>&1)"
echo "$description" | head -n 1 | grep -q "PartitionCount: 12" && pass "telemetry.raw.v1 has 12 partitions" || fail "telemetry.raw.v1 partitions"
echo "$description" | head -n 1 | grep -q "retention.ms=604800000" && pass "telemetry.raw.v1 keeps 7 days" || fail "telemetry.raw.v1 retention"
unknown="abuse.unknown.$RANDOM"
# The console producer exits 0 even when the send fails, so the error is read from its output.
output="$(echo "x" | docker exec -i "$kafka" "$KAFKA_TOOLS/kafka-console-producer.sh" --bootstrap-server localhost:9092 \
  --topic "$unknown" --producer-property max.block.ms=5000 2>&1)"
if echo "$output" | grep -q "not present in metadata"; then
  pass "publishing to an unknown topic fails"
else
  fail "publishing to an unknown topic did not fail"
fi
docker exec "$kafka" "$KAFKA_TOOLS/kafka-topics.sh" --bootstrap-server localhost:9092 --list 2>/dev/null | grep -q "$unknown" \
  && fail "the unknown topic was auto-created" || pass "the unknown topic was not auto-created"

echo
if [ "$failures" -eq 0 ]; then echo "ALL CHECKS PASSED"; else echo "$failures CHECK(S) FAILED"; exit 1; fi
