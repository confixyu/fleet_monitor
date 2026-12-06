import type { AlertView } from "../../api/types";

const SECOND_MS = 1000;
const MINUTE_S = 60;
const HOUR_S = 3600;
const DAY_S = 86_400;

const ALERT_TEXT: Record<string, string> = {
  PROLONGED_STOP_IN_CRITICAL_ZONE: "Detención prolongada en zona crítica",
};
const GENERIC_ALERT_TEXT = "Alerta de la flota";

/** Spanish description built from the alert fields (the backend message is English). */
export function formatAlertText(alert: Pick<AlertView, "alert_type" | "zone">): string {
  const base = ALERT_TEXT[alert.alert_type] ?? GENERIC_ALERT_TEXT;
  return alert.zone ? `${base} ${alert.zone.name}` : base;
}

/** "hace 3 min" style age of an instant; `now` is injected (epoch ms) so it stays pure. */
export function formatRelativeTime(iso: string, now: number): string {
  const seconds = Math.max(0, Math.floor((now - Date.parse(iso)) / SECOND_MS));
  if (seconds < MINUTE_S) return "hace unos segundos";
  if (seconds < HOUR_S) return `hace ${Math.floor(seconds / MINUTE_S)} min`;
  if (seconds < DAY_S) return `hace ${Math.floor(seconds / HOUR_S)} h`;
  return `hace ${Math.floor(seconds / DAY_S)} d`;
}
