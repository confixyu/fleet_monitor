import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";

import { fetchMe, logout } from "./api/client";
import { AlertList } from "./features/alerts/AlertList";
import { useNow } from "./features/alerts/useNow";
import { LoginForm } from "./features/auth/LoginForm";
import { ChatPanel } from "./features/chat/ChatPanel";
import { ConnectionIndicator } from "./features/connection/ConnectionIndicator";
import type { CreateMapAdapter } from "./features/map/mapAdapter";
import { FleetMap } from "./features/map/FleetMap";
import { createMapLibreAdapter } from "./features/map/mapLibreAdapter";
import { useFleetStream } from "./realtime/useFleetStream";
import { STATUS_LABELS } from "./features/map/MapLegend";
import { STATUS_COLORS } from "./features/map/vehicleGeoJson";
import { useFleetStore } from "./store/fleetStore";
import { countByStatus } from "./store/fleetSelectors";
import type { VehicleStatus } from "./api/types";

const ME_KEY = ["auth", "me"];
const ALERT_CLOCK_MS = 30_000;

// Fleet counter labels; "stopped" is plural here, unlike the map legend.
const COUNTER_LABELS: Record<VehicleStatus, string> = {
  ...STATUS_LABELS,
  stopped: "Detenidos",
};
const COUNTER_ORDER: VehicleStatus[] = ["moving", "stopped", "offline"];

function BrandIcon() {
  return (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <path d="M1 6h13v10H1zM14 10h4l4 3v3h-8z" strokeLinejoin="round" />
      <circle cx="6" cy="18" r="2" fill="currentColor" />
      <circle cx="18" cy="18" r="2" fill="currentColor" />
    </svg>
  );
}

function Dashboard({
  email,
  onLogout,
  onSessionLost,
  createMapAdapter,
}: {
  email: string;
  onLogout: () => void;
  onSessionLost: () => void;
  createMapAdapter: CreateMapAdapter;
}) {
  const connection = useFleetStream({ onSessionLost });
  const vehiclesById = useFleetStore((s) => s.vehicles);
  const alerts = useFleetStore((s) => s.alerts);
  const vehicles = useMemo(() => Object.values(vehiclesById), [vehiclesById]);
  const counts = useMemo(() => countByStatus(vehicles), [vehicles]);
  const now = useNow(ALERT_CLOCK_MS);

  return (
    <div className="dashboard">
      <header className="dashboard__bar">
        <span className="brand">
          <BrandIcon />
          Fleet Monitor
        </span>
        <ConnectionIndicator state={connection} />
        <ul className="counters" aria-label="Flota">
          {COUNTER_ORDER.map((status) => (
            <li key={status} className="counter">
              <span className="counter__dot" style={{ background: STATUS_COLORS[status] }} aria-hidden="true" />
              {COUNTER_LABELS[status]} <strong>{counts[status]}</strong>
            </li>
          ))}
        </ul>
        <span className="dashboard__user">{email}</span>
        <button type="button" className="btn btn--secondary" onClick={onLogout}>
          Salir
        </button>
      </header>
      <FleetMap vehicles={vehicles} createAdapter={createMapAdapter} />
      <aside className="dashboard__alerts">
        <section className="dashboard__section dashboard__section--alerts">
          <header className="card__head">
            <h2>Alertas</h2>
            <span className="badge" aria-label={`${alerts.length} alertas`}>
              {alerts.length}
            </span>
          </header>
          <div className="card__body">
            <AlertList alerts={alerts} now={now} />
          </div>
        </section>
        {/* Pinned below the alerts so the chat stays visible however many alerts there are. */}
        <section className="dashboard__section dashboard__section--chat">
          <header className="card__head card__head--stacked">
            <h2>Asistente</h2>
            <p className="card__subtitle">Pregunta sobre la flota en lenguaje natural</p>
          </header>
          <ChatPanel />
        </section>
      </aside>
    </div>
  );
}

export function App({ createMapAdapter = createMapLibreAdapter }: { createMapAdapter?: CreateMapAdapter }) {
  const client = useQueryClient();
  const me = useQuery({ queryKey: ME_KEY, queryFn: fetchMe });

  if (me.isPending) return <p>Cargando…</p>;
  // A failed session check (5xx, network) is not a logout: keep the session and offer a retry.
  if (me.isError) {
    return (
      <div className="login">
        <p role="alert">Servicio no disponible, intenta de nuevo en unos segundos.</p>
        <button type="button" onClick={() => void me.refetch()}>
          Reintentar
        </button>
      </div>
    );
  }
  if (!me.data) {
    return <LoginForm onSuccess={() => void client.invalidateQueries({ queryKey: ME_KEY })} />;
  }
  const onSessionLost = () => {
    useFleetStore.getState().reset();
    client.setQueryData(ME_KEY, null);
  };
  const onLogout = () => {
    void logout().finally(onSessionLost);
  };
  return <Dashboard email={me.data.email} onLogout={onLogout} onSessionLost={onSessionLost} createMapAdapter={createMapAdapter} />;
}
