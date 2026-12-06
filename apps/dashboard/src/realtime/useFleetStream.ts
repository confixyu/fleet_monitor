import { useEffect, useRef, useState } from "react";

import { fetchMe } from "../api/client";
import type { AlertView, ConnectionState, Operator, SnapshotEvent, VehiclesUpdatedEvent } from "../api/types";
import { useFleetStore } from "../store/fleetStore";

export const STREAM_URL = "/v1/stream";
// The server sends a heartbeat every 15 s; three misses mean a dead connection.
export const HEARTBEAT_TIMEOUT_MS = 45_000;
export const DOWN_AFTER_FAILURES = 5;
export const RECONNECT_BASE_MS = 1_000;
export const RECONNECT_MAX_MS = 30_000;
// A hung session check must not stall the reconnection.
export const SESSION_CHECK_TIMEOUT_MS = 5_000;

// Exponential backoff with full jitter, capped.
const backoffMs = (failures: number): number =>
  Math.random() * Math.min(RECONNECT_MAX_MS, RECONNECT_BASE_MS * 2 ** failures);

// Returns null for a malformed payload; the warning never includes the content.
const parse = <T,>(event: Event): T | null => {
  try {
    return JSON.parse((event as MessageEvent<string>).data) as T;
  } catch {
    console.warn("Ignoring a malformed stream message");
    return null;
  }
};

export interface FleetStreamOptions {
  /** Called when the session check before a reconnect returns 401. The stream is not retried. */
  onSessionLost?: () => void;
  /** Session check, injectable for tests. Resolves to null on 401 and rejects on network or 5xx errors. */
  checkSession?: () => Promise<Operator | null>;
}

/**
 * Subscribes to the SSE stream, feeds the store and reports the connection state.
 * The browser retries transient errors on its own; a closed source (for example a 502
 * while fleet-api is down) is recreated here with backoff. After DOWN_AFTER_FAILURES
 * consecutive failures the state is "down", but attempts continue. Before recreating a
 * closed source the session is checked: a 401 stops the stream and calls onSessionLost.
 */
export function useFleetStream({ onSessionLost, checkSession = fetchMe }: FleetStreamOptions = {}): ConnectionState {
  const [state, setState] = useState<ConnectionState>("connecting");
  // Kept in refs so changing callbacks never reopens the stream.
  const onSessionLostRef = useRef(onSessionLost);
  const checkSessionRef = useRef(checkSession);
  useEffect(() => {
    onSessionLostRef.current = onSessionLost;
    checkSessionRef.current = checkSession;
  });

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
        retry = setTimeout(() => void reopen(), backoffMs(failures));
      }
    };

    // A failed or timed-out check (network, 5xx, hang) is not a logout: reopen anyway, so a failure of the
    // new source keeps feeding the usual backoff.
    const reopen = async () => {
      let sessionLost = false;
      let timer: ReturnType<typeof setTimeout> | undefined;
      try {
        const timeout = new Promise<never>((_, reject) => {
          timer = setTimeout(() => reject(new Error("session check timed out")), SESSION_CHECK_TIMEOUT_MS);
        });
        sessionLost = (await Promise.race([checkSessionRef.current(), timeout])) === null;
      } catch {
        sessionLost = false;
      } finally {
        clearTimeout(timer);
      }
      if (stopped) return;
      if (sessionLost) {
        onSessionLostRef.current?.();
        return;
      }
      connect();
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
        const data = parse<SnapshotEvent>(e);
        if (data) store.onSnapshot(data);
      });
      es.addEventListener("vehicles.updated", (e) => {
        armWatchdog();
        const data = parse<VehiclesUpdatedEvent>(e);
        if (data) store.onVehiclesUpdated(data);
      });
      es.addEventListener("alert.created", (e) => {
        armWatchdog();
        const data = parse<AlertView>(e);
        if (data) store.onAlertCreated(data);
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
