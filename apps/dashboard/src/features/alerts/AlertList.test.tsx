import { render, screen } from "@testing-library/react";

import type { AlertView } from "../../api/types";
import { AlertList } from "./AlertList";

const alert = (message: string): AlertView => ({
  id: "1",
  alert_type: "PROLONGED_STOP_IN_CRITICAL_ZONE",
  severity: "critical",
  vehicle_id: "v",
  plate: "AAA-111",
  zone: { id: "z", name: "Puerto", zone_type: "critical" },
  message,
  triggered_at: "2026-01-01T00:00:00Z",
});

describe("AlertList", () => {
  it("F2: renders HTML in the message as literal text", () => {
    const payload = "<img src=x onerror=alert(1)>";
    const { container } = render(<AlertList alerts={[alert(payload)]} />);
    expect(screen.getByText(payload)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });

  it("shows plate and zone, and an empty state", () => {
    const { rerender } = render(<AlertList alerts={[alert("m")]} />);
    expect(screen.getByText(/AAA-111/)).toBeInTheDocument();
    expect(screen.getByText(/Puerto/)).toBeInTheDocument();
    rerender(<AlertList alerts={[]} />);
    expect(screen.getByText("Sin alertas abiertas")).toBeInTheDocument();
  });
});
