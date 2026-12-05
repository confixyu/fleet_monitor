import type { AlertView, VehicleView } from "../api/types";
import {
  applyAlertCreated,
  applySnapshot,
  applyVehiclesUpdated,
  emptyFleetState,
  MAX_ALERTS,
  useFleetStore,
} from "./fleetStore";

const vehicle = (id: string, over: Partial<VehicleView> = {}): VehicleView => ({
  vehicle_id: id,
  plate: `P-${id}`,
  status: "moving",
  lat: 1,
  lon: 2,
  speed_kmh: 30,
  last_seen_at: "2026-01-01T00:00:00Z",
  stopped_since: null,
  zone: null,
  ...over,
});

const alert = (id: string, over: Partial<AlertView> = {}): AlertView => ({
  id,
  alert_type: "PROLONGED_STOP_IN_CRITICAL_ZONE",
  severity: "critical",
  vehicle_id: "v1",
  plate: "P-v1",
  zone: null,
  message: `alert ${id}`,
  triggered_at: "2026-01-01T00:00:00Z",
  ...over,
});

describe("applySnapshot", () => {
  it("replaces all vehicles and alerts", () => {
    const before = applySnapshot(emptyFleetState, {
      vehicles: [vehicle("old")],
      open_alerts: [alert("old")],
    });
    const after = applySnapshot(before, { vehicles: [vehicle("a")], open_alerts: [alert("b")] });
    expect(Object.keys(after.vehicles)).toEqual(["a"]);
    expect(after.alerts.map((a) => a.id)).toEqual(["b"]);
  });
});

describe("applyVehiclesUpdated", () => {
  it("replaces by vehicle_id and keeps the others", () => {
    const start = applySnapshot(emptyFleetState, {
      vehicles: [vehicle("a"), vehicle("b")],
      open_alerts: [],
    });
    const next = applyVehiclesUpdated(start, {
      vehicles: [vehicle("a", { status: "stopped" }), vehicle("c")],
    });
    expect(next.vehicles["a"]?.status).toBe("stopped");
    expect(next.vehicles["b"]?.status).toBe("moving");
    expect(Object.keys(next.vehicles).sort()).toEqual(["a", "b", "c"]);
    expect(start.vehicles["a"]?.status).toBe("moving");
  });
});

describe("applyVehiclesUpdated ordering", () => {
  it("does not let an event older than the snapshot overwrite the vehicle", () => {
    const start = applySnapshot(emptyFleetState, {
      vehicles: [vehicle("a", { last_seen_at: "2026-01-01T00:10:00Z", status: "stopped" })],
      open_alerts: [],
    });
    const next = applyVehiclesUpdated(start, {
      vehicles: [vehicle("a", { last_seen_at: "2026-01-01T00:05:00Z", status: "moving" })],
    });
    expect(next.vehicles["a"]?.status).toBe("stopped");
    expect(next.vehicles["a"]?.last_seen_at).toBe("2026-01-01T00:10:00Z");
  });

  it("applies an event with the same or a newer last_seen_at", () => {
    const start = applySnapshot(emptyFleetState, { vehicles: [vehicle("a")], open_alerts: [] });
    const same = applyVehiclesUpdated(start, { vehicles: [vehicle("a", { lat: 9 })] });
    expect(same.vehicles["a"]?.lat).toBe(9);
    const newer = applyVehiclesUpdated(same, {
      vehicles: [vehicle("a", { lat: 10, last_seen_at: "2026-01-01T00:00:01Z" })],
    });
    expect(newer.vehicles["a"]?.lat).toBe(10);
  });
});

describe("applyAlertCreated", () => {
  it("keeps at most MAX_ALERTS alerts, dropping the oldest", () => {
    let s = emptyFleetState;
    for (let i = 0; i < MAX_ALERTS + 5; i += 1) s = applyAlertCreated(s, alert(String(i)));
    expect(s.alerts).toHaveLength(MAX_ALERTS);
    expect(s.alerts[0]?.id).toBe(String(MAX_ALERTS + 4));
  });

  it("bounds the alerts of a snapshot too", () => {
    const many = Array.from({ length: MAX_ALERTS + 3 }, (_, i) => alert(String(i)));
    const s = applySnapshot(emptyFleetState, { vehicles: [], open_alerts: many });
    expect(s.alerts).toHaveLength(MAX_ALERTS);
  });

  it("puts the newest alert first", () => {
    let s = applyAlertCreated(emptyFleetState, alert("1"));
    s = applyAlertCreated(s, alert("2"));
    expect(s.alerts.map((a) => a.id)).toEqual(["2", "1"]);
  });

  it("deduplicates by id", () => {
    let s = applyAlertCreated(emptyFleetState, alert("1"));
    s = applyAlertCreated(s, alert("1", { message: "again" }));
    expect(s.alerts).toHaveLength(1);
  });
});

describe("useFleetStore", () => {
  it("exposes the reducers as actions", () => {
    useFleetStore.getState().reset();
    useFleetStore.getState().onSnapshot({ vehicles: [vehicle("a")], open_alerts: [] });
    useFleetStore.getState().onAlertCreated(alert("x"));
    expect(Object.keys(useFleetStore.getState().vehicles)).toEqual(["a"]);
    expect(useFleetStore.getState().alerts).toHaveLength(1);
  });
});
