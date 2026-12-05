// Fleet simulator (k6). One virtual user = one seeded vehicle, sending batches with the token
// of its own device. Settings: VUS, INTERVAL_S, POINTS_PER_BATCH, DURATION, STOPPED_SHARE
// (see README.md). A share of the vehicles parks inside a critical zone of zones.json.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';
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

const P95_LIMIT_MS = 300; // RNF-03
const MAX_FAILED_RATE = 0.01;
const MAX_POINTS_PER_BATCH = 500; // contract limit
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

http.setResponseCallback(http.expectedStatuses(202));

export const options = {
  scenarios: {
    fleet: { executor: 'constant-vus', vus: VUS, duration: DURATION },
  },
  thresholds: {
    'http_req_duration{expected_response:true}': [`p(95)<${P95_LIMIT_MS}`],
    http_req_failed: [`rate<${MAX_FAILED_RATE}`],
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

function buildParkedBatch(vuIndex, ordinal, nowMs) {
  const anchor = parkedAnchor(ordinal);
  const stepMs = (INTERVAL_S * 1000) / POINTS_PER_BATCH;
  const jitter = () => (Math.random() * 2 - 1) * PARKED_JITTER_M;
  const points = [];
  for (let k = POINTS_PER_BATCH - 1; k >= 0; k--) {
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

function buildBatch(vuIndex, nowMs) {
  const ordinal = parkedOrdinal(vuIndex);
  if (ordinal >= 0) {
    return buildParkedBatch(vuIndex, ordinal, nowMs);
  }
  const route = ROUTES[vuIndex % ROUTES.length];
  const speedKmh = 25 + (vuIndex % 5) * 8;
  const startOffsetM = (vuIndex * 997) % 5000;
  const stepMs = (INTERVAL_S * 1000) / POINTS_PER_BATCH;
  const points = [];
  for (let k = POINTS_PER_BATCH - 1; k >= 0; k--) {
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

export default function () {
  const vuIndex = __VU - 1; // each VU is a different seeded vehicle
  const device = devices[vuIndex];
  if (__ITER === 0) {
    sleep(Math.random() * INTERVAL_S); // spread the VUs instead of sending 200 batches at once
  }
  const batch = buildBatch(vuIndex, Date.now());
  const response = http.post(`${TARGET_URL}/v1/telemetry/batches`, JSON.stringify(batch), {
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${device.token}` },
  });
  const ok = check(response, { 'accepted with 202': (r) => r.status === 202 });
  if (ok) {
    const body = response.json();
    batchesAccepted.add(1);
    pointsAccepted.add(body.accepted.length);
    pointsRejected.add(body.rejected.length);
  }
  sleep(INTERVAL_S);
}

export function handleSummary(data) {
  const count = (name) => (data.metrics[name] ? data.metrics[name].values.count : 0);
  const endedAt = new Date();
  const summary = {
    started_at: new Date(endedAt.getTime() - data.state.testRunDurationMs).toISOString(),
    ended_at: endedAt.toISOString(),
    vus: VUS,
    points_accepted: count('points_accepted'),
    points_rejected: count('points_rejected'),
    batches_accepted: count('batches_accepted'),
    thresholds_passed: Object.values(data.metrics).every(
      (m) => !m.thresholds || Object.values(m.thresholds).every((t) => t.ok),
    ),
    metrics: data.metrics,
  };
  const p95 = data.metrics['http_req_duration{expected_response:true}'];
  const line = `accepted points: ${summary.points_accepted}, rejected: ${summary.points_rejected}, ` +
    `p95: ${p95 ? p95.values['p(95)'].toFixed(1) : 'n/a'} ms, thresholds ok: ${summary.thresholds_passed}\n`;
  return { [SUMMARY_FILE]: JSON.stringify(summary, null, 2), stdout: line };
}
