# Fleet simulator (k6)

`fleet.js` simulates the seeded fleet: one virtual user per vehicle, each sending batches to
`POST /v1/telemetry/batches` with the token of its own device, along real corridors of Bogota.
Event ids are UUIDv7 generated in the script (no dependencies).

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
