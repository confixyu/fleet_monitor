import { useEffect, useRef } from "react";

import type { VehicleView } from "../../api/types";
import type { CreateMapAdapter, MapAdapter } from "./mapAdapter";
import { MapLegend } from "./MapLegend";

interface Props {
  vehicles: VehicleView[];
  createAdapter: CreateMapAdapter;
}

export function FleetMap({ vehicles, createAdapter }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const adapter = useRef<MapAdapter | null>(null);
  const latest = useRef(vehicles);

  useEffect(() => {
    const el = container.current;
    if (!el) return;
    let cancelled = false;
    void createAdapter(el).then((created) => {
      if (cancelled) {
        created.destroy();
        return;
      }
      adapter.current = created;
      created.setVehicles(latest.current);
    });
    return () => {
      cancelled = true;
      adapter.current?.destroy();
      adapter.current = null;
    };
  }, [createAdapter]);

  useEffect(() => {
    latest.current = vehicles;
    adapter.current?.setVehicles(vehicles);
  }, [vehicles]);

  return (
    <div className="map-wrap">
      <div ref={container} className="map" data-testid="fleet-map" />
      <MapLegend />
    </div>
  );
}
