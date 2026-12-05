import type { AlertView } from "../../api/types";

// Every field is rendered as a React text child (escaped); never as HTML (F2).
export function AlertList({ alerts }: { alerts: AlertView[] }) {
  if (alerts.length === 0) return <p className="alerts__empty">Sin alertas abiertas</p>;
  return (
    <ul className="alerts">
      {alerts.map((alert) => (
        <li key={alert.id} className={`alert alert--${alert.severity}`}>
          <strong>{alert.plate}</strong>
          {alert.zone ? <span> · {alert.zone.name}</span> : null}
          <time dateTime={alert.triggered_at}> · {new Date(alert.triggered_at).toLocaleTimeString()}</time>
          <p>{alert.message}</p>
        </li>
      ))}
    </ul>
  );
}
