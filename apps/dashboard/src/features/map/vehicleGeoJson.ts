import type { VehicleStatus, VehicleView } from "../../api/types";

export const STATUS_COLORS: Record<VehicleStatus, string> = {
  moving: "#2e9e4f",
  stopped: "#d9822b",
  offline: "#8a8f98",
};

export interface VehicleFeatureCollection {
  type: "FeatureCollection";
  features: {
    type: "Feature";
    geometry: { type: "Point"; coordinates: [number, number] };
    properties: { vehicle_id: string; plate: string; status: VehicleStatus };
  }[];
}

export function toFeatureCollection(vehicles: VehicleView[]): VehicleFeatureCollection {
  return {
    type: "FeatureCollection",
    features: vehicles.map((v) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: [v.lon, v.lat] },
      properties: { vehicle_id: v.vehicle_id, plate: v.plate, status: v.status },
    })),
  };
}
