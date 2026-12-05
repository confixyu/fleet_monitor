import type { VehicleView } from "../../api/types";

/** Thin seam over MapLibre so components can be tested without WebGL. */
export interface MapAdapter {
  setVehicles: (vehicles: VehicleView[]) => void;
  destroy: () => void;
}

export type CreateMapAdapter = (container: HTMLElement) => Promise<MapAdapter>;
