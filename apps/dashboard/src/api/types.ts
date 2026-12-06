// Hand-written API types (approved deviation, design.md decision 5). They mirror
// docs/05-data/api.md §3; the backend contract test pins VehicleView and AlertView.

export type VehicleStatus = "moving" | "stopped" | "offline";

export interface ZoneRef {
  id: string;
  name: string;
  zone_type: string;
}

export interface VehicleView {
  vehicle_id: string;
  plate: string;
  status: VehicleStatus;
  lat: number;
  lon: number;
  speed_kmh: number | null;
  last_seen_at: string;
  stopped_since: string | null;
  zone: ZoneRef | null;
}

export interface AlertView {
  id: string;
  alert_type: string;
  severity: string;
  vehicle_id: string;
  plate: string;
  zone: ZoneRef | null;
  message: string;
  triggered_at: string;
}

export interface Operator {
  id: string;
  email: string;
  role: string;
}

export interface SnapshotEvent {
  vehicles: VehicleView[];
  open_alerts: AlertView[];
}

export interface VehiclesUpdatedEvent {
  vehicles: VehicleView[];
}

export interface HeartbeatEvent {
  ts: string;
}

export type ConnectionState = "connecting" | "connected" | "reconnecting" | "down";
