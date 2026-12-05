import { useEffect, useState } from "react";

import type { AlertView, ConnectionState, SnapshotEvent, VehiclesUpdatedEvent } from "../api/types";
import { useFleetStore } from "../store/fleetStore";

export const STREAM_URL = "/v1/stream";
// The server sends a heartbeat every 15 s; three misses mean a dead connection.
export const HEARTBEAT_TIMEOUT_MS = 45_000;
export const DOWN_AFTER_FAILURES = 5;
export const RECONNECT_BASE_MS = 1_000;
export const RECONNECT_MAX_MS = 30_000;

// Exponential backoff with full jitter, capped.
const backoffMs = (failures: number): number =>
  Math.random() * Math.min(RECONNECT_MAX_MS, RECONNECT_BASE_MS * 2 ** failures);

const parse = <T,>(event: Event): T => JSON.parse((event as MessageEvent<string>).data) as T;

/**
 * Subscribes to the SSE stream, feeds the store and reports the connection state.
 * The browser retries transient errors on its own; a closed source (for example a 502
 * while fleet-api is down) is recreated here with backoff. After DOWN_AFTER_FAILURES
 * consecutive failures the state is "down", but attempts continue.
 */
export function useFleetStream(): ConnectionState {
  const [state, setState] = useState<ConnectionState>("reconnecting");

  useEffect(() => {
    const store = useFleetStore.getState();
    let source: EventSource | null = null;
    let failures = 0;
    let watchdog: ReturnType<typeof setTimeout> | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;

    const armWatchdog = () => {
      clearTimeout(watchdog);
      watchdog = setTimeout(() => fail(true), HEARTBEAT_TIMEOUT_MS);
    };

    const fail = (forceRecreate: boolean) => {
      clearTimeout(watchdog);
      failures += 1;
      setState(failures >= DOWN_AFTER_FAILURES ? "down" : "reconnecting");
      if (forceRecreate || source?.readyState === EventSource.CLOSED) {
        source?.close();
        clearTimeout(retry);
        retry = setTimeout(connect, backoffMs(failures));
      }
    };

    const connect = () => {
      if (stopped) return;
      const es = new EventSource(STREAM_URL, { withCredentials: true });
      source = es;
      es.onopen = () => {
        failures = 0;
        setState("connected");
        armWatchdog();
      };
      es.onerror = () => fail(false);
      es.addEventListener("snapshot", (e) => {
        armWatchdog();
        store.onSnapshot(parse<SnapshotEvent>(e));
      });
      es.addEventListener("vehicles.updated", (e) => {
        armWatchdog();
        store.onVehiclesUpdated(parse<VehiclesUpdatedEvent>(e));
      });
      es.addEventListener("alert.created", (e) => {
        armWatchdog();
        store.onAlertCreated(parse<AlertView>(e));
      });
      es.addEventListener("heartbeat", armWatchdog);
    };

    connect();
    return () => {
      stopped = true;
      clearTimeout(watchdog);
      clearTimeout(retry);
      source?.close();
    };
  }, []);

  return state;
}
