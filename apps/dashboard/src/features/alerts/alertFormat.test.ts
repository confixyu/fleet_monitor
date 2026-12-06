import type { AlertView } from "../../api/types";
import { formatAlertText, formatRelativeTime } from "./alertFormat";

const alert = (overrides: Partial<AlertView>): AlertView => ({
  id: "1",
  alert_type: "PROLONGED_STOP_IN_CRITICAL_ZONE",
  severity: "critical",
  vehicle_id: "v",
  plate: "AAA-111",
  zone: { id: "z", name: "Avenida Boyacá", zone_type: "critical" },
  message: "English backend message",
  triggered_at: "2026-01-01T00:00:00Z",
  ...overrides,
});

describe("formatAlertText", () => {
  it("describes a prolonged stop in a critical zone in Spanish", () => {
    expect(formatAlertText(alert({}))).toBe("Detención prolongada en zona crítica Avenida Boyacá");
  });

  it("omits the zone when there is none", () => {
    expect(formatAlertText(alert({ zone: null }))).toBe("Detención prolongada en zona crítica");
  });

  it("falls back to a generic Spanish text for an unknown type", () => {
    expect(formatAlertText(alert({ alert_type: "SOMETHING_NEW", zone: null }))).toBe("Alerta de la flota");
  });
});

describe("formatRelativeTime", () => {
  const now = Date.parse("2026-01-01T12:00:00Z");
  const ago = (seconds: number) => new Date(now - seconds * 1000).toISOString();

  it.each<[number, string]>([
    [10, "hace unos segundos"],
    [60, "hace 1 min"],
    [3 * 60 + 20, "hace 3 min"],
    [2 * 3600, "hace 2 h"],
    [3 * 86400, "hace 3 d"],
  ])("%i seconds ago reads %s", (seconds, expected) => {
    expect(formatRelativeTime(ago(seconds), now)).toBe(expected);
  });

  it("treats a future instant (clock skew) as just now", () => {
    expect(formatRelativeTime(ago(-30), now)).toBe("hace unos segundos");
  });
});
