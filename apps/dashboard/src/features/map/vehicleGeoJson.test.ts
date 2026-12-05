import type { VehicleView } from "../../api/types";
import { toFeatureCollection } from "./vehicleGeoJson";

describe("toFeatureCollection", () => {
  it("maps vehicles to points in [lon, lat] order with their status", () => {
    const v = { vehicle_id: "a", plate: "AAA", status: "stopped", lat: 10, lon: -70 } as VehicleView;
    const fc = toFeatureCollection([v]);
    expect(fc.features[0]?.geometry.coordinates).toEqual([-70, 10]);
    expect(fc.features[0]?.properties.status).toBe("stopped");
  });
});
