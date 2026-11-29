import test from "node:test";
import assert from "node:assert/strict";
import { applyFilters, sortRows, totals, flatten, fmtDuration, csv, localDay, mapTrips, boundsOf, hasPoint } from "../../custom_components/stellantis_trips/frontend/trips-logic.js";

const TZ = "Europe/Amsterdam";
const veh = [
  { id: "a", name: "Opel A", trips: [
    { id: "1", started_at: "2026-11-01T10:00:00+00:00", distance_km: 10, energy_wh: 2000, duration_s: 1200, avg_speed_kmh: 30 },
    { id: "2", started_at: "2026-11-02T10:00:00+00:00", distance_km: 30, energy_wh: null, duration_s: 1800 },
    { id: "3", started_at: "2026-11-03T23:30:00+00:00", distance_km: 0.5, energy_wh: 100, duration_s: 60 },
  ] },
  { id: "b", name: "Opel B", trips: [{ id: "4", started_at: "2026-11-02T08:00:00+00:00", distance_km: 20, energy_wh: 4000, duration_s: 1800 }] },
];
const rows = flatten(veh);

test("flatten keeps vehicle", () => {
  assert.equal(rows.length, 4);
  assert.equal(rows[3].vehicle, "Opel B");
});
test("vehicle filter", () => assert.deepEqual(applyFilters(rows, { vehicle: "b" }, TZ).map((r) => r.id), ["4"]));
test("date filter is inclusive and uses local day", () => {
  // 23:30 UTC on 3 Nov is 4 Nov in Amsterdam
  assert.equal(localDay("2026-11-03T23:30:00+00:00", TZ), "2026-11-04");
  assert.deepEqual(applyFilters(rows, { from: "2026-11-02", to: "2026-11-02" }, TZ).map((r) => r.id), ["2", "4"]);
  assert.deepEqual(applyFilters(rows, { from: "2026-11-04" }, TZ).map((r) => r.id), ["3"]);
});
test("min km", () => assert.deepEqual(applyFilters(rows, { minKm: "15" }, TZ).map((r) => r.id), ["2", "4"]));
test("min km 0 and empty do not hide trips", () => {
  assert.equal(applyFilters(rows, { minKm: "0" }, TZ).length, 4);
  assert.equal(applyFilters(rows, { minKm: "" }, TZ).length, 4);
});
test("energy filter", () => {
  assert.deepEqual(applyFilters(rows, { energy: "without" }, TZ).map((r) => r.id), ["2"]);
  assert.equal(applyFilters(rows, { energy: "with" }, TZ).length, 3);
});
test("text filter matches date and vehicle", () => {
  assert.deepEqual(applyFilters(rows, { text: "opel b" }, TZ).map((r) => r.id), ["4"]);
  assert.deepEqual(applyFilters(rows, { text: "2026-11-02" }, TZ).map((r) => r.id), ["2", "4"]);
});
test("sort puts missing last in both directions", () => {
  assert.deepEqual(sortRows(rows, "energy_wh", "desc").map((r) => r.id), ["4", "1", "3", "2"]);
  assert.deepEqual(sortRows(rows, "energy_wh", "asc").map((r) => r.id), ["3", "1", "4", "2"]);
  assert.deepEqual(sortRows(rows, "started_at", "desc").map((r) => r.id), ["3", "2", "4", "1"]);
});
test("sort does not mutate input", () => {
  const before = rows.map((r) => r.id).join();
  sortRows(rows, "distance_km", "asc");
  assert.equal(rows.map((r) => r.id).join(), before);
});
test("totals: consumption only from trips with energy and distance", () => {
  const t = totals(rows);
  assert.equal(t.trips, 4);
  assert.equal(t.km, 60.5);
  assert.equal(t.kwh, 6.1);
  // measured: ids 1,3,4 -> 30.5 km, 6100 Wh -> 20.0 kWh/100km
  assert.ok(Math.abs(t.consumption - 6100 / 30.5 / 10) < 1e-9);
});
test("totals of nothing", () => {
  const t = totals([]);
  assert.equal(t.trips, 0);
  assert.equal(t.consumption, null);
  assert.equal(t.avgSpeed, null);
});
test("duration format", () => {
  assert.equal(fmtDuration(null), "–");
  assert.equal(fmtDuration(1200), "20 min");
  assert.equal(fmtDuration(3900), "1 h 05 min");
});
test("csv escapes quotes and blanks", () => {
  const out = csv([{ vehicle: 'x"y', started_at: "s", distance_km: 1, energy_wh: null }]).split("\n");
  assert.equal(out.length, 2);
  assert.ok(out[1].includes('"x""y"'));
  assert.ok(out[1].includes('"s",,"1"'));
});

test("mapTrips keeps trips with at least one point and drops bad values", () => {
  const out = mapTrips([
    { id: "a", start_lat: 52.3731, start_lon: 4.8926, end_lat: 52.3791, end_lon: 4.9003 },
    { id: "b", end_lat: 52, end_lon: 5 },
    { id: "c" },
    { id: "d", start_lat: "x", start_lon: 5 },
    { id: "e", start_lat: 0, start_lon: 0 },
  ]);
  assert.deepEqual(out.map((t) => t.id), ["a", "b", "e"]);
  assert.equal(out[1].start, null);
  assert.deepEqual(out[2].start, [0, 0]); // 0,0 is a number, not "missing"
});
test("mapTrips ignores the raw stop position, only the derived end point counts", () => {
  const [t] = mapTrips([{ id: "x", start_lat: 52.3731, start_lon: 4.8926, stop_lat: 52.3731, stop_lon: 4.8926, end_lat: null, end_lon: null }]);
  assert.deepEqual(t.start, [52.3731, 4.8926]);
  assert.equal(t.stop, null);
});
test("hasPoint rejects NaN and null", () => {
  assert.equal(hasPoint(NaN, 1), false);
  assert.equal(hasPoint(null, 1), false);
  assert.equal(hasPoint(1.5, 2.5), true);
});
test("boundsOf covers all points, null when empty", () => {
  assert.equal(boundsOf([]), null);
  assert.equal(boundsOf([{ start: null, stop: null }]), null);
  assert.deepEqual(boundsOf([{ start: [51, 5], stop: [52, 6] }, { start: null, stop: [50, 7] }]), [[50, 5], [52, 7]]);
});
