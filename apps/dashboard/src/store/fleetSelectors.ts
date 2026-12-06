import type { VehicleStatus, VehicleView } from "../api/types";

export type StatusCounts = Record<VehicleStatus, number>;

/** Number of vehicles per status, for the fleet counters in the top bar. */
export function countByStatus(vehicles: VehicleView[]): StatusCounts {
  const counts: StatusCounts = { moving: 0, stopped: 0, offline: 0 };
  for (const vehicle of vehicles) counts[vehicle.status] += 1;
  return counts;
}
