import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";

import { fetchMe, logout } from "./api/client";
import { AlertList } from "./features/alerts/AlertList";
import { LoginForm } from "./features/auth/LoginForm";
import { ConnectionIndicator } from "./features/connection/ConnectionIndicator";
import type { CreateMapAdapter } from "./features/map/mapAdapter";
import { FleetMap } from "./features/map/FleetMap";
import { createMapLibreAdapter } from "./features/map/mapLibreAdapter";
import { useFleetStream } from "./realtime/useFleetStream";
import { useFleetStore } from "./store/fleetStore";

const ME_KEY = ["auth", "me"];

function Dashboard({ email, onLogout, createMapAdapter }: { email: string; onLogout: () => void; createMapAdapter: CreateMapAdapter }) {
  const connection = useFleetStream();
  const vehiclesById = useFleetStore((s) => s.vehicles);
  const alerts = useFleetStore((s) => s.alerts);
  const vehicles = useMemo(() => Object.values(vehiclesById), [vehiclesById]);

  return (
    <div className="dashboard">
      <header className="dashboard__bar">
        <ConnectionIndicator state={connection} />
        <span>{email}</span>
        <button type="button" onClick={onLogout}>
          Salir
        </button>
      </header>
      <FleetMap vehicles={vehicles} createAdapter={createMapAdapter} />
      <aside className="dashboard__alerts">
        <h2>Alertas</h2>
        <AlertList alerts={alerts} />
      </aside>
    </div>
  );
}

export function App({ createMapAdapter = createMapLibreAdapter }: { createMapAdapter?: CreateMapAdapter }) {
  const client = useQueryClient();
  const me = useQuery({ queryKey: ME_KEY, queryFn: fetchMe });

  if (me.isPending) return <p>Cargando…</p>;
  if (!me.data) {
    return <LoginForm onSuccess={() => void client.invalidateQueries({ queryKey: ME_KEY })} />;
  }
  const onLogout = () => {
    void logout().finally(() => {
      useFleetStore.getState().reset();
      client.setQueryData(ME_KEY, null);
    });
  };
  return <Dashboard email={me.data.email} onLogout={onLogout} createMapAdapter={createMapAdapter} />;
}
