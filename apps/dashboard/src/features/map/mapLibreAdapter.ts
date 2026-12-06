import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import type { CreateMapAdapter } from "./mapAdapter";
import { STATUS_COLORS, toFeatureCollection } from "./vehicleGeoJson";

const SOURCE_ID = "vehicles";
const OSM_TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const OSM_ATTRIBUTION = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
const INITIAL_CENTER: [number, number] = [-74.08, 4.65]; // Bogota, where the seeded zones and the simulator run
const INITIAL_ZOOM = 11;
const OSM_MAX_ZOOM = 19;
const CIRCLE_RADIUS_PX = 6;

// MapLibre is loaded lazily so that tests (jsdom, no WebGL) never import it.
export const createMapLibreAdapter: CreateMapAdapter = async (container) => {
  const maplibre = await import("maplibre-gl");
  // MapLibre looks for its worker next to its own module, a file Vite does not emit; without it the
  // GeoJSON vehicle layer never renders. Bundle the worker as an asset and point MapLibre at it.
  maplibre.setWorkerUrl(workerUrl);
  const map = new maplibre.Map({
    container,
    center: INITIAL_CENTER,
    zoom: INITIAL_ZOOM,
    style: {
      version: 8,
      sources: {
        osm: {
          type: "raster",
          tiles: [OSM_TILES],
          tileSize: 256,
          maxzoom: OSM_MAX_ZOOM,
          attribution: OSM_ATTRIBUTION,
        },
      },
      layers: [{ id: "osm", type: "raster", source: "osm" }],
    },
  });

  let pending = toFeatureCollection([]);
  let ready = false;
  const push = () => {
    const source = map.getSource(SOURCE_ID);
    if (source && "setData" in source) (source as { setData: (d: unknown) => void }).setData(pending);
  };

  map.on("load", () => {
    map.addSource(SOURCE_ID, { type: "geojson", data: pending as never });
    map.addLayer({
      id: SOURCE_ID,
      type: "circle",
      source: SOURCE_ID,
      paint: {
        "circle-radius": CIRCLE_RADIUS_PX,
        "circle-stroke-width": 1,
        "circle-stroke-color": "#ffffff",
        "circle-color": [
          "match",
          ["get", "status"],
          "moving",
          STATUS_COLORS.moving,
          "stopped",
          STATUS_COLORS.stopped,
          STATUS_COLORS.offline,
        ],
      },
    });
    ready = true;
    push();
  });

  return {
    setVehicles: (vehicles) => {
      pending = toFeatureCollection(vehicles);
      if (ready) push();
    },
    destroy: () => map.remove(),
  };
};
