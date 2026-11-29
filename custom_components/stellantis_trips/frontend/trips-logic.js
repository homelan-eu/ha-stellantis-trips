// Pure trip logic for the panel: no DOM, so it can be tested with Node.

export const COLUMNS = [
  { key: "started_at", label: "date", numeric: false },
  { key: "distance_km", label: "distance", numeric: true },
  { key: "energy_wh", label: "energy", numeric: true },
  { key: "consumption_kwh_100km", label: "consumption", numeric: true },
  { key: "avg_speed_kmh", label: "speed", numeric: true },
  { key: "duration_s", label: "duration", numeric: true },
  { key: "start_odometer_km", label: "odometer", numeric: true },
];

// Flatten the websocket answer into rows that know their vehicle.
export function flatten(vehicles) {
  const rows = [];
  for (const v of vehicles || []) {
    for (const t of v.trips || []) rows.push({ ...t, vehicle_id: v.id, vehicle: v.name });
  }
  return rows;
}

const has = (v) => v !== null && v !== undefined;

// filters: {vehicle, from: "YYYY-MM-DD", to: "YYYY-MM-DD" (inclusive), minKm, energy: "all"|"with"|"without", text}
// Dates are local calendar days in `timeZone` (default: the browser's).
export function localDay(iso, timeZone) {
  const d = new Date(iso);
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
  }).format(d);
  return parts; // YYYY-MM-DD
}

export function applyFilters(rows, f = {}, timeZone) {
  const text = (f.text || "").trim().toLowerCase();
  return rows.filter((r) => {
    if (f.vehicle && f.vehicle !== "all" && r.vehicle_id !== f.vehicle) return false;
    const day = localDay(r.started_at, timeZone);
    if (f.from && day < f.from) return false;
    if (f.to && day > f.to) return false;
    if (has(f.minKm) && f.minKm !== "" && !((r.distance_km ?? 0) >= Number(f.minKm))) return false;
    if (f.energy === "with" && !has(r.energy_wh)) return false;
    if (f.energy === "without" && has(r.energy_wh)) return false;
    if (text) {
      const hay = `${day} ${r.vehicle} ${r.started_at}`.toLowerCase();
      if (!hay.includes(text)) return false;
    }
    return true;
  });
}

// Sort by column; missing values always last, regardless of direction.
export function sortRows(rows, key, dir = "desc") {
  const sign = dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const x = a[key], y = b[key];
    if (!has(x) && !has(y)) return 0;
    if (!has(x)) return 1;
    if (!has(y)) return -1;
    if (x < y) return -1 * sign;
    if (x > y) return 1 * sign;
    return 0;
  });
}

// Totals over the filtered selection. Consumption only uses trips that have BOTH energy and distance.
export function totals(rows) {
  let km = 0, wh = 0, seconds = 0, measuredKm = 0, measuredWh = 0;
  for (const r of rows) {
    if (has(r.distance_km)) km += r.distance_km;
    if (has(r.energy_wh)) wh += r.energy_wh;
    if (has(r.duration_s)) seconds += r.duration_s;
    if (has(r.energy_wh) && r.distance_km > 0) {
      measuredKm += r.distance_km;
      measuredWh += r.energy_wh;
    }
  }
  return {
    trips: rows.length,
    km,
    kwh: wh / 1000,
    seconds,
    consumption: measuredKm > 0 ? (measuredWh / measuredKm) / 10 : null,
    avgSpeed: seconds > 0 && km > 0 ? km / (seconds / 3600) : null,
  };
}

export function fmtDuration(seconds) {
  if (!has(seconds)) return "–";
  const m = Math.round(seconds / 60);
  return m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min` : `${m} min`;
}

export function csv(rows) {
  const head = ["vehicle", "started_at", "stopped_at", "distance_km", "energy_wh",
    "consumption_kwh_100km", "avg_speed_kmh", "duration_s", "start_odometer_km"];
  const cell = (v) => (has(v) ? `"${String(v).replace(/"/g, '""')}"` : "");
  return [head.join(","), ...rows.map((r) => head.map((k) => cell(r[k])).join(","))].join("\n");
}

// --- map support -----------------------------------------------------------------

export const hasPoint = (lat, lon) =>
  typeof lat === "number" && typeof lon === "number" && Number.isFinite(lat) && Number.isFinite(lon);

// Trips that can be drawn: at least a start or an end point. The end point is the one the
// backend worked out (start of the next trip), not the API's own stop position, which is often
// just a copy of the start.
export function mapTrips(rows) {
  const out = [];
  for (const r of rows) {
    const start = hasPoint(r.start_lat, r.start_lon) ? [r.start_lat, r.start_lon] : null;
    const stop = hasPoint(r.end_lat, r.end_lon) ? [r.end_lat, r.end_lon] : null;
    if (start || stop) out.push({ id: r.id, start, stop });
  }
  return out;
}

// [[south, west], [north, east]] around every point, or null when there are none.
export function boundsOf(trips) {
  let s = Infinity, w = Infinity, n = -Infinity, e = -Infinity;
  for (const t of trips) {
    for (const p of [t.start, t.stop]) {
      if (!p) continue;
      s = Math.min(s, p[0]); n = Math.max(n, p[0]);
      w = Math.min(w, p[1]); e = Math.max(e, p[1]);
    }
  }
  return s === Infinity ? null : [[s, w], [n, e]];
}
