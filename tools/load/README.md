# Fleet simulator (k6)

`fleet.js` simulates the seeded fleet: one virtual user per vehicle, each sending batches to
`POST /v1/telemetry/batches` with the token of its own device, along real corridors of Bogota.
Event ids are UUIDv7 generated in the script (no dependencies).

A share of the vehicles (`STOPPED_SHARE`, 10 % by default, spread evenly over the vehicle indexes)
does not drive: it parks inside one of the critical zones of `infra/db/seeds/zones.json` (the same
file the seeds load; `k6` mounts it read-only at `/seeds/zones.json`), below 1 km/h and within
8.5 m of its spot. The processor then marks it `stopped`, and after `STOP_ALERT_MINUTES` raises
one `PROLONGED_STOP_IN_CRITICAL_ZONE` alert per stop.

## Run

```sh
make keys          # once
make up            # starts the system and seeds the vehicles
make load-tokens   # one token per seeded device -> secrets/k6-device-tokens.json (git-ignored)
make load          # runs k6 in the `load` profile; exit code != 0 if a threshold fails
```

| Variable | Default | Meaning |
|---|---|---|
| `VUS` | 200 | Simulated vehicles (at most `SEED_VEHICLES`, 500 by default) |
| `INTERVAL_S` | 10 | Seconds between batches of each vehicle |
| `POINTS_PER_BATCH` | 2 | Points per batch (1 to 500) |
| `DURATION` | 5m | Length of the run |
| `STOPPED_SHARE` | 0.1 | Fraction of the vehicles (0 to 1) that park inside a critical zone |

Example: `make load VUS=50 DURATION=1m INTERVAL_S=5`. Default sizing: about 20 requests/s and
40 points/s (design decision 12).

Thresholds: p95 of `http_req_duration{expected_response:true}` below 300 ms and
`http_req_failed` below 1 %. The summary goes to `tools/load/results/summary.json`
(git-ignored); `points_accepted` is the number of points the ingestion accepted.

## Verify that the data arrived

1. Wait until the processor has drained the topic (the lag column must be 0):

   ```sh
   docker compose -f infra/docker-compose.yml exec kafka /opt/kafka/bin/kafka-consumer-groups.sh \
     --bootstrap-server localhost:9092 --describe --group processor
   ```

2. Count the points of the run (`started_at` comes from `summary.json`) and look for duplicates,
   with the read-only role:

   ```sh
   STARTED_AT=$(python3 -c "import json; print(json.load(open('tools/load/results/summary.json'))['started_at'])")
   docker compose -f infra/docker-compose.yml exec -e PGPASSWORD="$(cat secrets/verify_ro_password)" db \
     psql -h 127.0.0.1 -U verify_ro -d fleet -c "
       SELECT count(*)                                   AS points,
              count(*) - count(DISTINCT (vehicle_id, recorded_at)) AS duplicates
       FROM telemetry.telemetry_points
       WHERE received_at >= '$STARTED_AT'"
   ```

`points` must equal `points_accepted` from the summary and `duplicates` must be 0 (the primary
key `(vehicle_id, recorded_at)` makes duplicates impossible; the query proves it).

## Verify stopped vehicles and alerts

For a quick demo use `STOP_ALERT_MINUTES=2` in the processor and a run longer than 2 minutes
(`make load VUS=100 DURATION=4m`). With `STOPPED_SHARE=0.1`, about 10 % of the vehicles must be
`stopped` in a critical zone, each with exactly one alert:

```sh
PSQL="docker compose -f infra/docker-compose.yml exec -T -e PGPASSWORD=$(cat secrets/verify_ro_password) db psql -h 127.0.0.1 -U verify_ro -d fleet"

# Stopped vehicles per zone
$PSQL -c "
  SELECT z.name, z.zone_type, count(*) AS stopped
  FROM fleet.vehicle_state s JOIN fleet.zones z ON z.id = s.current_zone_id
  WHERE s.status = 'stopped' GROUP BY z.name, z.zone_type ORDER BY z.name"

# Alerts: one per stop (the count of duplicates must be 0)
$PSQL -c "
  SELECT count(*) AS alerts,
         count(*) - count(DISTINCT stop_id) AS duplicates
  FROM fleet.alerts WHERE alert_type = 'PROLONGED_STOP_IN_CRITICAL_ZONE'"
```
