import { render, screen } from "@testing-library/react";

import type { AlertView } from "../../api/types";
import { AlertList } from "./AlertList";

const NOW = Date.parse("2026-01-01T00:03:20Z");

const alert = (message: string, plate = "AAA-111", zoneName = "Puerto"): AlertView => ({
  id: "1",
  alert_type: "PROLONGED_STOP_IN_CRITICAL_ZONE",
  severity: "critical",
  vehicle_id: "v",
  plate,
  zone: { id: "z", name: zoneName, zone_type: "critical" },
  message,
  triggered_at: "2026-01-01T00:00:00Z",
});

describe("AlertList", () => {
  it("F2: renders HTML in the plate and zone as literal text", () => {
    const payload = "<img src=x onerror=alert(1)>";
    const { container } = render(<AlertList alerts={[alert("m", payload, payload)]} now={NOW} />);
    expect(screen.getAllByText(new RegExp(payload.replace(/[()]/g, "\\$&"))).length).toBeGreaterThan(0);
    expect(container.querySelector("img")).toBeNull();
  });

  it("shows the plate, the zone, a Spanish description and the relative time, not the backend message", () => {
    render(<AlertList alerts={[alert("English backend message")]} now={NOW} />);
    expect(screen.getByText("AAA-111")).toBeInTheDocument();
    expect(screen.getByText("Detención prolongada en zona crítica Puerto")).toBeInTheDocument();
    expect(screen.getByText("hace 3 min")).toBeInTheDocument();
    expect(screen.queryByText("English backend message")).not.toBeInTheDocument();
  });

  it("shows an empty state", () => {
    render(<AlertList alerts={[]} now={NOW} />);
    expect(screen.getByText("Sin alertas abiertas")).toBeInTheDocument();
  });
});
