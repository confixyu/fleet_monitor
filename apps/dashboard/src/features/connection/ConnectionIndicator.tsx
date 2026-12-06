import type { ConnectionState } from "../../api/types";

const LABELS: Record<ConnectionState, string> = {
  connecting: "Conectando",
  connected: "Conectado",
  reconnecting: "Reconectando",
  down: "Caído",
};

export function ConnectionIndicator({ state }: { state: ConnectionState }) {
  return (
    <span role="status" data-state={state} className={`connection connection--${state}`}>
      <span className="connection__dot" aria-hidden="true" />
      {LABELS[state]}
    </span>
  );
}
