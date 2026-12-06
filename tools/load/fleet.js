// Fleet simulator (k6). One virtual user = one seeded vehicle, sending batches with the token
// of its own device. Settings: VUS, INTERVAL_S, POINTS_PER_BATCH, DURATION, STOPPED_SHARE,
// DUPLICATE_SHARE, ERROR_SHARE (see README.md). A share of the vehicles parks inside a critical
// zone of zones.json. Each iteration sends a valid batch, a duplicate of the last valid batch or
// an invalid request from a catalog, and every kind has its own expected status and threshold.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter, Trend } from 'k6/metrics';
import { SharedArray } from 'k6/data';

const TARGET_URL = __ENV.TARGET_URL || 'http://127.0.0.1:8001';
const TOKENS_FILE = __ENV.TOKENS_FILE || '../../secrets/k6-device-tokens.json';
const SUMMARY_FILE = __ENV.SUMMARY_FILE || 'results/summary.json';
const VUS = parseInt(__ENV.VUS || '200', 10);
const INTERVAL_S = parseFloat(__ENV.INTERVAL_S || '10');
const POINTS_PER_BATCH = parseInt(__ENV.POINTS_PER_BATCH || '2', 10);
const DURATION = __ENV.DURATION || '5m';
const ZONES_FILE = __ENV.ZONES_FILE || '../../infra/db/seeds/zones.json';
const STOPPED_SHARE = parseFloat(__ENV.STOPPED_SHARE || '0.1');
const DUPLICATE_SHARE = parseFloat(__ENV.DUPLICATE_SHARE || '0.1'); // RF-50
const ERROR_SHARE = parseFloat(__ENV.ERROR_SHARE || '0.05'); // RF-50

const P95_LIMIT_MS = 300; // RNF-03
const MAX_FAILED_RATE = 0.01;
const MAX_POINTS_PER_BATCH = 500; // contract limit
const FUTURE_OFFSET_MS = 3600 * 1000; // an hour ahead: far beyond any clock-skew tolerance
const SIGNATURE_TAMPER_OFFSET = 10; // a character well inside the signature, not its padding bits
const INVALID_LATITUDE = 91;
const HTTP_ACCEPTED = 202;
const HTTP_SERVER_ERROR = 500;
const KMH_TO_MS = 1000 / 3600;
const EARTH_M_PER_DEG = 111320;
const BOGOTA_LAT_RAD = (4.65 * Math.PI) / 180;

// A parked vehicle must stay under 1 km/h and move less than 10 m (stop thresholds of the domain
// are 3 km/h and 30 m; these are well inside them). GPS jitter is +-JITTER_M per axis, so any two
// points are at most 2 * sqrt(2) * JITTER_M = 8.5 m apart.
const PARKED_SPEED_KMH = 0.5;
const PARKED_JITTER_M = 3;
const PARKED_SPREAD_M = 60; // parked vehicles of the same zone do not share one spot

// Real corridors of Bogota as (lat, lon) waypoints; vehicles drive them back and forth.
const ROUTES = [
  [[4.6097, -74.0817], [4.6486, -74.0996], [4.6697, -74.1150], [4.6980, -74.1430]], // Calle 26 to El Dorado
  [[4.6097, -74.0690], [4.6533, -74.0643], [4.7110, -74.0550], [4.7600, -74.0450]], // Carrera 7 north
  [[4.5981, -74.0760], [4.6280, -74.0830], [4.6700, -74.0900], [4.7200, -74.0690]], // Caracas / Autopista Norte
  [[4.5700, -74.1500], [4.6100, -74.1330], [4.6500, -74.1250], [4.6900, -74.1200]], // Av. Boyaca
];

const devices = new SharedArray('devices', () => JSON.parse(open(TOKENS_FILE)));
// open() only works in the init context, which is where this runs.
const criticalZones = new SharedArray('critical_zones', () =>
  JSON.parse(open(ZONES_FILE)).filter((z) => z.zone_type === 'critical'),
);

const pointsAccepted = new Counter('points_accepted');
const pointsRejected = new Counter('points_rejected');
const batchesAccepted = new Counter('batches_accepted');
const requestsValid = new Counter('requests_valid');
const requestsDuplicate = new Counter('requests_duplicate');
const requestsError = new Counter('requests_error');
const serverErrors = new Counter('server_errors'); // any 5xx, whatever the kind of request
// Wall-clock time (ms) of the first request of each VU; its minimum is when the run really started.
const firstRequestMs = new Trend('first_request_ms');

export const options = {
  scenarios: {
    fleet: { executor: 'constant-vus', vus: VUS, duration: DURATION },
  },
  thresholds: {
    'http_req_duration{kind:valid}': [`p(95)<${P95_LIMIT_MS}`],
    'http_req_failed{kind:valid}': [`rate<${MAX_FAILED_RATE}`],
    'http_req_failed{kind:duplicate}': ['rate==0'], // every duplicate answers 202
    'http_req_failed{kind:error}': ['rate==0'], // every invalid request gets its expected 4xx
    server_errors: ['count==0'],
  },
};

export function setup() {
  if (devices.length < VUS) {
    throw new Error(`VUS=${VUS} but only ${devices.length} device tokens: run make load-tokens`);
  }
  if (!(STOPPED_SHARE >= 0 && STOPPED_SHARE <= 1)) {
    throw new Error('STOPPED_SHARE must be between 0 and 1');
  }
  if (STOPPED_SHARE > 0 && criticalZones.length === 0) {
    throw new Error(`no critical zone in ${ZONES_FILE}`);
  }
  if (POINTS_PER_BATCH < 1 || POINTS_PER_BATCH > MAX_POINTS_PER_BATCH) {
    throw new Error(`POINTS_PER_BATCH must be between 1 and ${MAX_POINTS_PER_BATCH}`);
  }
  if (!(DUPLICATE_SHARE >= 0 && ERROR_SHARE >= 0 && DUPLICATE_SHARE + ERROR_SHARE <= 1)) {
    throw new Error('DUPLICATE_SHARE and ERROR_SHARE must be >= 0 and add up to at most 1');
  }
}

// UUIDv7 (RFC 9562): 48-bit millisecond timestamp, version 7, variant 10, random remainder.
function uuidV7(ms) {
  const hex = (n, width) => n.toString(16).padStart(width, '0');
  const rand = (bits) => Math.floor(Math.random() * 2 ** bits);
  const ts = hex(ms, 12);
  const randA = hex(rand(12), 3);
  const variant = hex(0x8 | rand(2), 1);
  return `${ts.slice(0, 8)}-${ts.slice(8)}-7${randA}-${variant}${hex(rand(12), 3)}-${hex(rand(24), 6)}${hex(rand(24), 6)}`;
}

function segmentLengthM(a, b) {
  const dLat = (b[0] - a[0]) * EARTH_M_PER_DEG;
  const dLon = (b[1] - a[1]) * EARTH_M_PER_DEG * Math.cos(BOGOTA_LAT_RAD);
  return Math.hypot(dLat, dLon);
}

// Position after `distanceM` along the route, bouncing at both ends.
function positionOnRoute(route, distanceM) {
  const lengths = route.slice(1).map((p, i) => segmentLengthM(route[i], p));
  const total = lengths.reduce((a, b) => a + b, 0);
  const cycle = distanceM % (2 * total);
  let remaining = cycle <= total ? cycle : 2 * total - cycle;
  const forward = cycle <= total;
  for (let i = 0; i < lengths.length; i++) {
    if (remaining <= lengths[i] || i === lengths.length - 1) {
      const f = Math.min(remaining / lengths[i], 1);
      const [a, b] = [route[i], route[i + 1]];
      const lat = a[0] + (b[0] - a[0]) * f;
      const lon = a[1] + (b[1] - a[1]) * f;
      const heading = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI;
      return { lat, lon, heading: ((forward ? heading : heading + 180) + 360) % 360 };
    }
    remaining -= lengths[i];
  }
  throw new Error('unreachable');
}

// Vehicle i is parked when floor((i + 1) * share) steps up, which spreads exactly
// round(VUS * share) parked vehicles evenly over the indexes. Returns the ordinal, or -1.
function parkedOrdinal(vuIndex) {
  const before = Math.floor(vuIndex * STOPPED_SHARE + 1e-9);
  const after = Math.floor((vuIndex + 1) * STOPPED_SHARE + 1e-9);
  return after > before ? before : -1;
}

// Anchor inside the critical zone: its bounding-box centre plus a fixed spread per vehicle.
// The seeded zones are rectangles, so the centre is inside; the spread (60 m) keeps it inside.
function parkedAnchor(ordinal) {
  const ring = criticalZones[ordinal % criticalZones.length].polygon.coordinates[0];
  const lons = ring.map((c) => c[0]);
  const lats = ring.map((c) => c[1]);
  const angle = ordinal * 2.399963; // golden angle: spreads vehicles around the centre
  const radius = PARKED_SPREAD_M * Math.sqrt(((ordinal * 7) % 10) / 10);
  return {
    lat: (Math.min(...lats) + Math.max(...lats)) / 2 + (radius * Math.sin(angle)) / EARTH_M_PER_DEG,
    lon: (Math.min(...lons) + Math.max(...lons)) / 2 +
      (radius * Math.cos(angle)) / (EARTH_M_PER_DEG * Math.cos(BOGOTA_LAT_RAD)),
  };
}

function buildParkedBatch(vuIndex, ordinal, nowMs, count) {
  const anchor = parkedAnchor(ordinal);
  const stepMs = (INTERVAL_S * 1000) / count;
  const jitter = () => (Math.random() * 2 - 1) * PARKED_JITTER_M;
  const points = [];
  for (let k = count - 1; k >= 0; k--) {
    const t = Math.floor(nowMs - k * stepMs);
    points.push({
      event_id: uuidV7(t),
      recorded_at: new Date(t).toISOString(),
      lat: Number((anchor.lat + jitter() / EARTH_M_PER_DEG).toFixed(6)),
      lon: Number((anchor.lon + jitter() / (EARTH_M_PER_DEG * Math.cos(BOGOTA_LAT_RAD))).toFixed(6)),
      accuracy_m: 5 + (vuIndex % 10),
      speed_kmh: Number((Math.random() * PARKED_SPEED_KMH).toFixed(2)),
      heading_deg: 0,
      battery_pct: Math.max(5, 100 - Math.floor(t / 60000) % 95),
    });
  }
  return { batch_id: uuidV7(nowMs), device_sent_at: new Date(nowMs).toISOString(), points };
}

function buildBatch(vuIndex, nowMs, count = POINTS_PER_BATCH) {
  const ordinal = parkedOrdinal(vuIndex);
  if (ordinal >= 0) {
    return buildParkedBatch(vuIndex, ordinal, nowMs, count);
  }
  const route = ROUTES[vuIndex % ROUTES.length];
  const speedKmh = 25 + (vuIndex % 5) * 8;
  const startOffsetM = (vuIndex * 997) % 5000;
  const stepMs = (INTERVAL_S * 1000) / count;
  const points = [];
  for (let k = count - 1; k >= 0; k--) {
    // Points cover (now - INTERVAL_S, now], so consecutive batches never share a timestamp.
    const t = Math.floor(nowMs - k * stepMs);
    const pos = positionOnRoute(route, startOffsetM + speedKmh * KMH_TO_MS * (t / 1000));
    points.push({
      event_id: uuidV7(t),
      recorded_at: new Date(t).toISOString(),
      lat: Number(pos.lat.toFixed(6)),
      lon: Number(pos.lon.toFixed(6)),
      accuracy_m: 5 + (vuIndex % 10),
      speed_kmh: speedKmh,
      heading_deg: Number(Math.min(pos.heading, 359.9).toFixed(1)),
      battery_pct: Math.max(5, 100 - Math.floor(t / 60000) % 95),
    });
  }
  return { batch_id: uuidV7(nowMs), device_sent_at: new Date(nowMs).toISOString(), points };
}

const JSON_HEADERS = { 'Content-Type': 'application/json' };

// Invalid requests, each with the status the ingestion documents for it (docs/05-data/api.md).
// `build` returns the raw body and the token (or null) of the request.
const ERROR_CATALOG = [
  {
    name: 'broken_json',
    expected: 400,
    build: (device, batch) => ({ body: JSON.stringify(batch).slice(0, 40), token: device.token }),
  },
  {
    name: 'latitude_out_of_range',
    expected: 422, // every point is out of range: a single bad point would be rejected alone (202)
    build: (device, batch) => {
      batch.points.forEach((p) => { p.lat = INVALID_LATITUDE; });
      return { body: JSON.stringify(batch), token: device.token };
    },
  },
  {
    name: 'missing_required_field',
    expected: 422,
    build: (device, batch) => {
      delete batch.points[0].recorded_at;
      return { body: JSON.stringify(batch), token: device.token };
    },
  },
  {
    name: 'future_timestamp',
    expected: 422, // every point is rejected
    build: (device, batch) => {
      const future = new Date(Date.now() + FUTURE_OFFSET_MS).toISOString();
      batch.points.forEach((p) => { p.recorded_at = future; });
      return { body: JSON.stringify(batch), token: device.token };
    },
  },
  {
    name: 'too_many_points',
    expected: 422,
    build: (device, batch) => {
      while (batch.points.length <= MAX_POINTS_PER_BATCH) {
        batch.points.push({ ...batch.points[0], event_id: uuidV7(Date.now()) });
      }
      return { body: JSON.stringify(batch), token: device.token };
    },
  },
  {
    name: 'vehicle_id_in_body', // control B2: the vehicle comes from the token only
    expected: 422,
    build: (device, batch) => {
      batch.vehicle_id = 'VH-0001';
      return { body: JSON.stringify(batch), token: device.token };
    },
  },
  {
    name: 'tampered_signature', // control B1
    expected: 401,
    build: (device, batch) => {
      const signatureStart = device.token.lastIndexOf('.') + 1;
      const at = signatureStart + SIGNATURE_TAMPER_OFFSET;
      const swapped = device.token[at] === 'A' ? 'B' : 'A';
      const token = device.token.slice(0, at) + swapped + device.token.slice(at + 1);
      return { body: JSON.stringify(batch), token };
    },
  },
  {
    name: 'no_token', // control B1
    expected: 401,
    build: (device, batch) => ({ body: JSON.stringify(batch), token: null }),
  },
];

// Last valid batch of this VU (module state is per VU), to resend it as a duplicate.
let lastValid = null;
let firstRequestSent = false;

function post(batch, token, kind, expected, extraTags = {}) {
  if (!firstRequestSent) {
    firstRequestMs.add(Date.now());
    firstRequestSent = true;
  }
  const headers = { ...JSON_HEADERS };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (batch.batch_id) {
    headers['Idempotency-Key'] = batch.batch_id;
  }
  const response = http.post(`${TARGET_URL}/v1/telemetry/batches`, batch.raw, {
    headers,
    tags: { kind, ...extraTags },
    responseCallback: http.expectedStatuses(expected),
  });
  if (response.status >= HTTP_SERVER_ERROR) {
    serverErrors.add(1);
  }
  return response;
}

function sendValid(vuIndex, device) {
  const batch = buildBatch(vuIndex, Date.now());
  const sent = { batch_id: batch.batch_id, raw: JSON.stringify(batch) };
  requestsValid.add(1);
  const response = post(sent, device.token, 'valid', HTTP_ACCEPTED);
  if (check(response, { 'valid accepted with 202': (r) => r.status === HTTP_ACCEPTED })) {
    // Only an accepted batch can be duplicated: a resend of a failed one would add rows that
    // points_accepted never counted.
    lastValid = sent;
    const body = response.json();
    batchesAccepted.add(1);
    pointsAccepted.add(body.accepted.length); // only valid batches add points: duplicates add none
    pointsRejected.add(body.rejected.length);
  }
}

function sendDuplicate(device) {
  requestsDuplicate.add(1);
  const response = post(lastValid, device.token, 'duplicate', HTTP_ACCEPTED);
  check(response, { 'duplicate accepted with 202': (r) => r.status === HTTP_ACCEPTED });
}

function sendError(vuIndex, device) {
  const errorCase = ERROR_CATALOG[Math.floor(Math.random() * ERROR_CATALOG.length)];
  const { body, token } = errorCase.build(device, buildBatch(vuIndex, Date.now()));
  requestsError.add(1);
  const response = post({ raw: body }, token, 'error', errorCase.expected, { case: errorCase.name });
  check(response, { [`${errorCase.name} rejected with ${errorCase.expected}`]: (r) => r.status === errorCase.expected });
}

export default function () {
  const vuIndex = __VU - 1; // each VU is a different seeded vehicle
  const device = devices[vuIndex];
  if (__ITER === 0) {
    sleep(Math.random() * INTERVAL_S); // spread the VUs instead of sending 200 batches at once
  }
  const draw = Math.random();
  if (!lastValid) {
    sendValid(vuIndex, device); // the first request of a VU is always valid: nothing to duplicate yet
  } else if (draw < ERROR_SHARE) {
    sendError(vuIndex, device);
  } else if (draw < ERROR_SHARE + DUPLICATE_SHARE) {
    sendDuplicate(device);
  } else {
    sendValid(vuIndex, device);
  }
  sleep(INTERVAL_S);
}

export function handleSummary(data) {
  const count = (name) => (data.metrics[name] ? data.metrics[name].values.count : 0);
  const endedAt = new Date();
  // The earliest first request is exact; ended_at minus the duration is late by the time the
  // summary takes and would leave out the first rows of the run.
  const firstRequest = data.metrics.first_request_ms;
  const startedAtMs = firstRequest
    ? firstRequest.values.min
    : endedAt.getTime() - data.state.testRunDurationMs;
  const summary = {
    started_at: new Date(startedAtMs).toISOString(),
    ended_at: endedAt.toISOString(),
    vus: VUS,
    points_accepted: count('points_accepted'),
    points_rejected: count('points_rejected'),
    batches_accepted: count('batches_accepted'),
    requests_valid: count('requests_valid'),
    requests_duplicate: count('requests_duplicate'),
    requests_error: count('requests_error'),
    server_errors: count('server_errors'),
    thresholds_passed: Object.values(data.metrics).every(
      (m) => !m.thresholds || Object.values(m.thresholds).every((t) => t.ok),
    ),
    metrics: data.metrics,
  };
  const p95 = data.metrics['http_req_duration{kind:valid}'];
  const line = `accepted points: ${summary.points_accepted}, rejected: ${summary.points_rejected}, ` +
    `requests valid/duplicate/error: ${summary.requests_valid}/${summary.requests_duplicate}/${summary.requests_error}, ` +
    `5xx: ${summary.server_errors}, ` +
    `p95: ${p95 ? p95.values['p(95)'].toFixed(1) : 'n/a'} ms, thresholds ok: ${summary.thresholds_passed}\n`;
  return { [SUMMARY_FILE]: JSON.stringify(summary, null, 2), stdout: line };
}
