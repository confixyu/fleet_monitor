import type { AlertView } from "../../api/types";
import { formatAlertText, formatRelativeTime } from "./alertFormat";

// Every field is rendered as a React text child (escaped); never as HTML (F2).
export function AlertList({ alerts, now }: { alerts: AlertView[]; now: number }) {
  if (alerts.length === 0) return <p className="alerts__empty">Sin alertas abiertas</p>;
  return (
    <ul className="alerts">
      {alerts.map((alert) => (
        <li key={alert.id} className={`alert alert--${alert.severity}`}>
          <div className="alert__head">
            <strong className="alert__plate">{alert.plate}</strong>
            {alert.zone ? <span className="alert__zone">{alert.zone.name}</span> : null}
            <time className="alert__time" dateTime={alert.triggered_at}>
              {formatRelativeTime(alert.triggered_at, now)}
            </time>
          </div>
          <p className="alert__text">{formatAlertText(alert)}</p>
        </li>
      ))}
    </ul>
  );
}
