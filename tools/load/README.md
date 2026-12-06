# Fleet simulator (k6)

`fleet.js` simulates the seeded fleet: one virtual user per vehicle, each sending batches to
`POST /v1/telemetry/batches` with the token of its own device, along real corridors of Bogota.
Event ids are UUIDv7 generated in the script (no dependencies).

A share of the vehicles (`STOPPED_SHARE`, 10 % by default, spread evenly over the vehicle indexes)
does not drive: it parks inside one of the critical zones of `infra/db/seeds/zones.json` (the same
file the seeds load; `k6` mounts it read-only at `/seeds/zones.json`), below 1 km/h and within
8.5 m of its spot. The processor then marks it `stopped`, and after `STOP_ALERT_MINUTES` raises
one `PROLONGED_STOP_IN_CRITICAL_ZONE` alert per stop.

Every iteration of a vehicle sends one of three kinds of request (the first one is always valid):

- **valid** (about 85 %): a fresh batch; must answer `202`.
- **duplicate** (`DUPLICATE_SHARE`): the last valid batch of the vehicle again, byte for byte (same
  `event_id`s and `Idempotency-Key`); must answer `202` and adds no point to `points_accepted`.
- **error** (`ERROR_SHARE`): one invalid request picked at random from a catalog, each with its
  expected status: broken JSON (`400`), latitude 91, missing `recorded_at`, future timestamps,
  501 points and `vehicle_id` in the body (`422`), token with a tampered signature and no token
  (`401`). Controls B1 and B2 of `docs/04-security/SECURITY.md`.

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
| `DUPLICATE_SHARE` | 0.1 | Fraction of the iterations that resend the last valid batch |
| `ERROR_SHARE` | 0.05 | Fraction of the iterations that send an invalid request (`DUPLICATE_SHARE + ERROR_SHARE` at most 1) |

Example: `make load VUS=50 DURATION=1m INTERVAL_S=5`. Default sizing: about 20 requests/s and
40 points/s (design decision 12).

Thresholds, per kind of request (`kind` tag):

| Threshold | Limit |
|---|---|
| `http_req_duration{kind:valid}` p95 | below 300 ms (RNF-03) |
| `http_req_failed{kind:valid}` | below 1 % |
| `http_req_failed{kind:duplicate}` | 0 (all answer `202`) |
| `http_req_failed{kind:error}` | 0 (all get their expected `4xx`) |
| `server_errors` (any `5xx`) | 0 |

The summary goes to `tools/load/results/summary.json` (git-ignored). `points_accepted` is the
number of unique points the ingestion accepted from valid batches (duplicates and errors add
none); `requests_valid`, `requests_duplicate`, `requests_error` and `server_errors` count the
requests. Do not run the mobile app or other producers during a run: their points would fall in
the same time window.

## Verify that the data arrived

```sh
make verify-load   # after make load; exit code 1 if anything does not add up
```

`tools/load/verify.py` (standard library only) waits up to 120 s for the lag of the `processor`
group to reach 0, then queries the database with the read-only role `verify_ro`. It reads the
password from `secrets/verify_ro_password` and hands it to `psql` through the environment, never
on a command line. It prints a table and fails if:

- the rows of `telemetry.telemetry_points` since `started_at` differ from `points_accepted`
  (a loss or a duplicate);
- a stop has more than one alert;
- k6 reported any `5xx`;
- the lag does not reach 0 (the lag left is shown).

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
