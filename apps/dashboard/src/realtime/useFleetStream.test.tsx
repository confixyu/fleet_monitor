import { act, renderHook } from "@testing-library/react";

import { useFleetStore } from "../store/fleetStore";
import { FakeEventSource } from "./fakeEventSource";
import { DOWN_AFTER_FAILURES, HEARTBEAT_TIMEOUT_MS, RECONNECT_MAX_MS, useFleetStream } from "./useFleetStream";

const vehicle = {
  vehicle_id: "a",
  plate: "AAA",
  status: "moving",
  lat: 1,
  lon: 2,
  speed_kmh: 10,
  last_seen_at: "2026-01-01T00:00:00Z",
  stopped_since: null,
  zone: null,
};
const alert = {
  id: "al1",
  alert_type: "PROLONGED_STOP_IN_CRITICAL_ZONE",
  severity: "critical",
  vehicle_id: "a",
  plate: "AAA",
  zone: null,
  message: "m",
  triggered_at: "2026-01-01T00:00:00Z",
};

beforeEach(() => {
  vi.useFakeTimers();
  FakeEventSource.reset();
  vi.stubGlobal("EventSource", FakeEventSource);
  useFleetStore.getState().reset();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("useFleetStream", () => {
  it("opens /v1/stream with credentials", () => {
    renderHook(() => useFleetStream());
    expect(FakeEventSource.last.url).toBe("/v1/stream");
    expect(FakeEventSource.last.init).toEqual({ withCredentials: true });
  });

  it("starts connecting, then connected on open", () => {
    const { result } = renderHook(() => useFleetStream());
    expect(result.current).toBe("connecting");
    act(() => FakeEventSource.last.open());
    expect(result.current).toBe("connected");
  });

  it("feeds the store from snapshot, vehicles.updated and alert.created", () => {
    renderHook(() => useFleetStream());
    const es = FakeEventSource.last;
    act(() => {
      es.open();
      es.emit("snapshot", { vehicles: [vehicle], open_alerts: [] });
    });
    expect(useFleetStore.getState().vehicles["a"]?.status).toBe("moving");
    act(() => es.emit("vehicles.updated", { vehicles: [{ ...vehicle, status: "stopped" }] }));
    expect(useFleetStore.getState().vehicles["a"]?.status).toBe("stopped");
    act(() => es.emit("alert.created", alert));
    expect(useFleetStore.getState().alerts.map((a) => a.id)).toEqual(["al1"]);
  });

  it("goes reconnecting on a transient error and connected again on reopen", () => {
    const { result } = renderHook(() => useFleetStream());
    act(() => FakeEventSource.last.open());
    act(() => FakeEventSource.last.failTransient());
    expect(result.current).toBe("reconnecting");
    act(() => FakeEventSource.last.open());
    expect(result.current).toBe("connected");
  });

  it("recreates a closed source with backoff and goes down after repeated failures", () => {
    const { result } = renderHook(() => useFleetStream());
    for (let i = 0; i < DOWN_AFTER_FAILURES; i += 1) {
      expect(result.current).toBe(i === 0 ? "connecting" : "reconnecting");
      act(() => FakeEventSource.last.failFatal());
      act(() => {
        vi.advanceTimersByTime(RECONNECT_MAX_MS * 2);
      });
    }
    expect(result.current).toBe("down");
    expect(FakeEventSource.instances.length).toBe(DOWN_AFTER_FAILURES + 1);
    // The API comes back: the next attempt recovers.
    act(() => FakeEventSource.last.open());
    expect(result.current).toBe("connected");
  });

  it("treats a silent stream as reconnecting after missing heartbeats", () => {
    const { result } = renderHook(() => useFleetStream());
    act(() => FakeEventSource.last.open());
    const first = FakeEventSource.last;
    act(() => {
      vi.advanceTimersByTime(HEARTBEAT_TIMEOUT_MS + 1);
    });
    expect(result.current).toBe("reconnecting");
    expect(first.readyState).toBe(FakeEventSource.CLOSED);
    act(() => {
      vi.advanceTimersByTime(RECONNECT_MAX_MS);
    });
    expect(FakeEventSource.last).not.toBe(first);
  });

  it("heartbeats keep the watchdog quiet", () => {
    const { result } = renderHook(() => useFleetStream());
    act(() => FakeEventSource.last.open());
    for (let i = 0; i < 4; i += 1) {
      act(() => {
        vi.advanceTimersByTime(HEARTBEAT_TIMEOUT_MS - 1000);
        FakeEventSource.last.emit("heartbeat", { ts: "x" });
      });
    }
    expect(result.current).toBe("connected");
    expect(FakeEventSource.instances).toHaveLength(1);
  });

  it("closes the source on unmount", () => {
    const { unmount } = renderHook(() => useFleetStream());
    const es = FakeEventSource.last;
    unmount();
    expect(es.readyState).toBe(FakeEventSource.CLOSED);
  });
});
