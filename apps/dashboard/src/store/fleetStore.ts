import { create } from "zustand";

import type { AlertView, SnapshotEvent, VehicleView, VehiclesUpdatedEvent } from "../api/types";

export interface FleetState {
  vehicles: Record<string, VehicleView>;
  alerts: AlertView[];
}

/** The dashboard keeps the most recent alerts only (the server snapshot is bounded too). */
export const MAX_ALERTS = 200;

export const emptyFleetState: FleetState = { vehicles: {}, alerts: [] };

const indexById = (vehicles: VehicleView[]): Record<string, VehicleView> =>
  Object.fromEntries(vehicles.map((v) => [v.vehicle_id, v]));

const recent = (alerts: AlertView[]): AlertView[] => alerts.slice(0, MAX_ALERTS);

export const applySnapshot = (_state: FleetState, event: SnapshotEvent): FleetState => ({
  vehicles: indexById(event.vehicles),
  alerts: recent(event.open_alerts),
});

/** A vehicle state is applied only if it is as recent as the one held (an old event never wins). */
const isNotOlder = (incoming: VehicleView, current: VehicleView | undefined): boolean =>
  current === undefined || Date.parse(incoming.last_seen_at) >= Date.parse(current.last_seen_at);

export const applyVehiclesUpdated = (state: FleetState, event: VehiclesUpdatedEvent): FleetState => {
  const vehicles = { ...state.vehicles };
  for (const incoming of event.vehicles) {
    if (isNotOlder(incoming, vehicles[incoming.vehicle_id])) vehicles[incoming.vehicle_id] = incoming;
  }
  return { ...state, vehicles };
};

export const applyAlertCreated = (state: FleetState, alert: AlertView): FleetState =>
  state.alerts.some((a) => a.id === alert.id)
    ? state
    : { ...state, alerts: recent([alert, ...state.alerts]) };

interface FleetActions {
  onSnapshot: (event: SnapshotEvent) => void;
  onVehiclesUpdated: (event: VehiclesUpdatedEvent) => void;
  onAlertCreated: (alert: AlertView) => void;
  reset: () => void;
}

export const useFleetStore = create<FleetState & FleetActions>()((set) => ({
  ...emptyFleetState,
  onSnapshot: (event) => set((s) => applySnapshot(s, event)),
  onVehiclesUpdated: (event) => set((s) => applyVehiclesUpdated(s, event)),
  onAlertCreated: (alert) => set((s) => applyAlertCreated(s, alert)),
  reset: () => set(emptyFleetState),
}));
