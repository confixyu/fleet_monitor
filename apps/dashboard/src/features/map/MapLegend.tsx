import type { VehicleStatus } from "../../api/types";
import { STATUS_COLORS } from "./vehicleGeoJson";

export const STATUS_LABELS: Record<VehicleStatus, string> = {
  moving: "En movimiento",
  stopped: "Detenido",
  offline: "Sin señal",
};
const ORDER: VehicleStatus[] = ["moving", "stopped", "offline"];

export function MapLegend() {
  return (
    <ul className="map-legend" aria-label="Leyenda del mapa">
      {ORDER.map((status) => (
        <li key={status}>
          <span className="map-legend__dot" style={{ background: STATUS_COLORS[status] }} aria-hidden="true" />
          {STATUS_LABELS[status]}
        </li>
      ))}
    </ul>
  );
}
