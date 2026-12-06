import type { VehicleStatus, VehicleView } from "../api/types";
import { countByStatus } from "./fleetSelectors";

const vehicle = (id: string, status: VehicleStatus): VehicleView => ({
  vehicle_id: id,
  plate: id,
  status,
  lat: 0,
  lon: 0,
  speed_kmh: null,
  last_seen_at: "2026-01-01T00:00:00Z",
  stopped_since: null,
  zone: null,
});

describe("countByStatus", () => {
  it("counts zero for every status when there are no vehicles", () => {
    expect(countByStatus([])).toEqual({ moving: 0, stopped: 0, offline: 0 });
  });

  it("counts vehicles per status", () => {
    const vehicles = [vehicle("a", "moving"), vehicle("b", "moving"), vehicle("c", "stopped"), vehicle("d", "offline")];
    expect(countByStatus(vehicles)).toEqual({ moving: 2, stopped: 1, offline: 1 });
  });
});
