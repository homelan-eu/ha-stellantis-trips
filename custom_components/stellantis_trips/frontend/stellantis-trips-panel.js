// The integration appends ?v=<version> to this module's URL. Everything it loads gets the same
// suffix, so after an update the browser cannot keep serving stale copies of the helper files.
const VERSION = new URL(import.meta.url).search;
// Loaded lazily (no top-level await), so the custom element is defined the moment this module
// runs: Home Assistant creates the panel element right after importing the module.
let applyFilters, sortRows, totals, flatten, fmtDuration, localDay, csv, mapTrips, boundsOf;
const logicReady = import(`./trips-logic.js${VERSION}`).then((m) => {
  ({ applyFilters, sortRows, totals, flatten, fmtDuration, localDay, csv, mapTrips, boundsOf } = m);
});

const BASE = new URL(".", import.meta.url).href;

// Leaflet is bundled with the integration (no CDN); loaded only when the map is switched on.
let leafletPromise = null;
function loadLeaflet() {
  if (!leafletPromise) {
    leafletPromise = new Promise((resolve, reject) => {
      if (window.L) { resolve(window.L); return; }
      const script = document.createElement("script");
      script.src = `${BASE}vendor/leaflet.js${VERSION}`;
      script.onload = () => resolve(window.L);
      script.onerror = () => { leafletPromise = null; reject(new Error("leaflet")); };
      document.head.appendChild(script);
    });
  }
  return leafletPromise;
}

const TEXT = {
  en: {
    title: "Trips", vehicle: "Vehicle", all: "All", from: "From", to: "To", minKm: "Min. km",
    energy: "Energy", any: "Any", withE: "With energy", withoutE: "Without energy",
    search: "Search", reset: "Reset", export: "Export CSV", loading: "Loading…",
    none: "No trips match these filters.", noMap: "No location stored for these trips.", mapHint: "Click a trip to show it on the map; click again for the whole selection. The end point is where the next trip started (for the newest trip: the car's current position, when enabled): the Stellantis API often reports the start again as the end.", start: "Start", stop: "End", error: "Could not load trips.",
    date: "Date", time: "Time", distance: "Distance", energyCol: "Energy",
    consumption: "Consumption", speed: "Speed", duration: "Duration", odometer: "Odometer",
    total: "Selection", trips: "trips", of: "of",
  },
  nl: {
    title: "Ritten", vehicle: "Voertuig", all: "Alle", from: "Van", to: "Tot", minKm: "Min. km",
    energy: "Energie", any: "Alles", withE: "Met energie", withoutE: "Zonder energie",
    search: "Zoeken", reset: "Wissen", export: "Exporteer CSV", loading: "Laden…",
    none: "Geen ritten voldoen aan deze filters.", noMap: "Geen locatie bewaard voor deze ritten.", mapHint: "Klik op een rit om hem op de kaart te zien; klik nogmaals voor de hele selectie. Het eindpunt is waar de volgende rit begon (bij de nieuwste rit: de actuele positie van de auto, als die optie aan staat): de Stellantis-API geeft het begin vaak nogmaals door als eindpunt.", start: "Start", stop: "Einde", error: "Ritten laden mislukt.",
    date: "Datum", time: "Tijd", distance: "Afstand", energyCol: "Energie",
    consumption: "Verbruik", speed: "Snelheid", duration: "Duur", odometer: "Tellerstand",
    total: "Selectie", trips: "ritten", of: "van",
  },
};

const COLS = [
  ["started_at", "date"], ["distance_km", "distance"], ["energy_wh", "energyCol"],
  ["consumption_kwh_100km", "consumption"], ["avg_speed_kmh", "speed"],
  ["duration_s", "duration"], ["start_odometer_km", "odometer"],
];

const STYLE = `
  :host { display: block; background: var(--primary-background-color); color: var(--primary-text-color);
    min-height: 100%; font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
  header { display: flex; align-items: center; gap: 8px; padding: 0 16px; height: 56px;
    background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); }
  header h1 { font-size: 20px; font-weight: 400; margin: 0; flex: 1; }
  header button.menu { background: none; border: 0; color: inherit; font-size: 24px; cursor: pointer; }
  main { padding: 16px; max-width: 1200px; margin: 0 auto; }
  .filters { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; margin-bottom: 16px; }
  label { display: flex; flex-direction: column; font-size: 12px; color: var(--secondary-text-color); gap: 4px; }
  input, select { font: inherit; font-size: 14px; padding: 8px; border-radius: 6px; min-width: 110px;
    color: var(--primary-text-color); background: var(--card-background-color);
    border: 1px solid var(--divider-color); }
  button.btn { font: inherit; padding: 8px 14px; border-radius: 6px; cursor: pointer;
    border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
  .card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px);
    box-shadow: var(--ha-card-box-shadow, none); border: 1px solid var(--divider-color); overflow-x: auto; }
  table { border-collapse: collapse; width: 100%; font-size: 14px; }
  th, td { padding: 10px 12px; text-align: right; white-space: nowrap; }
  th:first-child, td:first-child, th.vehicle, td.vehicle { text-align: left; }
  thead th { cursor: pointer; user-select: none; position: sticky; top: 0; background: var(--card-background-color);
    border-bottom: 2px solid var(--divider-color); color: var(--secondary-text-color); font-weight: 500; }
  thead th.sorted { color: var(--primary-color); }
  tbody tr { border-bottom: 1px solid var(--divider-color); }
  tbody tr:hover { background: var(--secondary-background-color); }
  tfoot td { font-weight: 600; border-top: 2px solid var(--divider-color); background: var(--secondary-background-color); }
  .muted { color: var(--secondary-text-color); }
  .empty, .state { padding: 24px; text-align: center; color: var(--secondary-text-color); }
  :host(.dark) .leaflet-tile-pane { filter: invert(1) hue-rotate(180deg) brightness(0.9) contrast(0.9); }
  .mapbox { margin-bottom: 16px; }
  #map { height: 340px; border-radius: 12px; border: 1px solid var(--divider-color); z-index: 0; }
  .maphint { font-size: 12px; color: var(--secondary-text-color); margin: 4px 2px 0; }
  tbody tr.selected { background: var(--secondary-background-color); outline: 2px solid var(--primary-color); outline-offset: -2px; }
  tbody tr.clickable { cursor: pointer; }
  .summary { display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 16px; }
  .tile { background: var(--card-background-color); border: 1px solid var(--divider-color);
    border-radius: 12px; padding: 10px 16px; min-width: 110px; }
  .tile b { display: block; font-size: 20px; }
  .tile span { font-size: 12px; color: var(--secondary-text-color); }
  @media (max-width: 700px) { .hide-sm { display: none; } main { padding: 8px; } }
`;

class StellantisTripsPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._rows = [];
    this._state = "loading";
    this._sort = { key: "started_at", dir: "desc" };
    this._filters = { vehicle: "all", from: "", to: "", minKm: "", energy: "all", text: "" };
    this._vehicles = [];
    this._requested = false;
    this._showMap = false;
    this._selected = null;
    this._map = null;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._requested) {
      this._requested = true;
      this._load();
    }
  }
  set narrow(v) { this._narrow = v; this._render(); }
  set panel(_) {}
  set route(_) {}

  get _t() {
    const lang = (this._hass?.locale?.language || this._hass?.language || "en").slice(0, 2);
    return TEXT[lang] || TEXT.en;
  }
  get _tz() { return this._hass?.config?.time_zone; }
  get _lang() { return this._hass?.locale?.language || this._hass?.language || "en"; }

  async _load() {
    try {
      await logicReady;
      const res = await this._hass.callWS({ type: "stellantis_trips/get_trips" });
      this._vehicles = res.vehicles;
      this._rows = flatten(res.vehicles);
      this._state = "ready";
      this._showMap = !!res.show_map;
    } catch (e) {
      console.error("stellantis_trips panel:", e);
      this._state = "error";
    }
    this._render();
  }

  _filtered() {
    return sortRows(applyFilters(this._rows, this._filters, this._tz), this._sort.key, this._sort.dir);
  }

  _num(v, digits = 1) {
    return v === null || v === undefined ? "–"
      : new Intl.NumberFormat(this._lang, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v);
  }

  _date(iso) {
    return new Intl.DateTimeFormat(this._lang, { timeZone: this._tz, weekday: "short", day: "numeric", month: "short", year: "numeric" }).format(new Date(iso));
  }
  _time(iso) {
    return new Intl.DateTimeFormat(this._lang, { timeZone: this._tz, hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
  }

  _render() {
    const t = this._t;
    const root = this.shadowRoot;
    // Keep focus/typing in inputs: only rebuild the results, not the filter bar, when it exists.
    if (!root.querySelector("main")) {
      root.innerHTML = `<link rel="stylesheet" href="${BASE}vendor/leaflet.css${VERSION}"><style>${STYLE}</style>
        <header><button class="menu" id="menu" aria-label="menu">☰</button><h1 id="title"></h1>
          <button class="btn" id="export"></button></header>
        <main><div class="filters" id="filters"></div><div class="mapbox" id="mapbox" hidden><div id="map"></div><div class="maphint" id="maphint"></div></div><div id="results"></div></main>`;
      root.getElementById("menu").addEventListener("click", () =>
        this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true })));
      root.getElementById("export").addEventListener("click", () => this._export());
      this._buildFilters();
    }
    root.getElementById("title").textContent = t.title;
    root.getElementById("export").textContent = t.export;
    root.getElementById("export").style.display = this._state === "ready" ? "" : "none";
    this._buildFilters(true);
    this._renderResults();
  }

  _buildFilters(onlyLabels = false) {
    const t = this._t, f = this._filters, box = this.shadowRoot.getElementById("filters");
    if (onlyLabels && box.dataset.lang === t.title && box.dataset.veh === String(this._vehicles.length)) return;
    box.dataset.lang = t.title;
    box.dataset.veh = String(this._vehicles.length);
    const opt = (v, l, sel) => `<option value="${v}" ${sel ? "selected" : ""}>${l}</option>`;
    box.innerHTML = `
      ${this._vehicles.length > 1 ? `<label>${t.vehicle}<select id="f-vehicle">${opt("all", t.all, f.vehicle === "all")}${
        this._vehicles.map((v) => opt(v.id, v.name, f.vehicle === v.id)).join("")}</select></label>` : ""}
      <label>${t.from}<input type="date" id="f-from" value="${f.from}"></label>
      <label>${t.to}<input type="date" id="f-to" value="${f.to}"></label>
      <label>${t.minKm}<input type="number" min="0" step="1" id="f-min" value="${f.minKm}" style="min-width:80px;width:80px"></label>
      <label>${t.energy}<select id="f-energy">${opt("all", t.any, f.energy === "all")}${opt("with", t.withE, f.energy === "with")}${opt("without", t.withoutE, f.energy === "without")}</select></label>
      <label>${t.search}<input type="search" id="f-text" value="${f.text}" placeholder="2026-11"></label>
      <button class="btn" id="f-reset">${t.reset}</button>`;
    const bind = (id, key, ev = "input") => {
      const el = box.querySelector(id);
      if (el) el.addEventListener(ev, () => { this._filters[key] = el.value; this._renderResults(); });
    };
    bind("#f-vehicle", "vehicle", "change"); bind("#f-from", "from"); bind("#f-to", "to");
    bind("#f-min", "minKm"); bind("#f-energy", "energy", "change"); bind("#f-text", "text");
    box.querySelector("#f-reset").addEventListener("click", () => {
      this._filters = { vehicle: "all", from: "", to: "", minKm: "", energy: "all", text: "" };
      box.dataset.veh = "";
      this._buildFilters();
      this._renderResults();
    });
  }

  _renderResults() {
    const t = this._t, out = this.shadowRoot.getElementById("results");
    if (this._state === "loading") { out.innerHTML = `<div class="state">${t.loading}</div>`; return; }
    if (this._state === "error") { out.innerHTML = `<div class="state">${t.error}</div>`; return; }
    const rows = this._filtered();
    const tot = totals(rows);
    const multi = this._vehicles.length > 1;
    const arrow = (k) => (this._sort.key === k ? (this._sort.dir === "asc" ? " ▲" : " ▼") : "");
    const head = COLS.map(([k, l]) =>
      `<th data-key="${k}" class="${this._sort.key === k ? "sorted" : ""} ${["start_odometer_km", "avg_speed_kmh"].includes(k) ? "hide-sm" : ""}">${t[l]}${arrow(k)}</th>`).join("");
    const body = rows.map((r) => `<tr>
        <td>${this._date(r.started_at)} <span class="muted">${this._time(r.started_at)}${r.stopped_at ? "–" + this._time(r.stopped_at) : ""}</span>${multi ? ` <span class="muted vehicle">· ${r.vehicle}</span>` : ""}</td>
        <td>${this._num(r.distance_km)} km</td>
        <td>${r.energy_wh === null || r.energy_wh === undefined ? "–" : this._num(r.energy_wh / 1000) + " kWh"}</td>
        <td>${r.consumption_kwh_100km === null || r.consumption_kwh_100km === undefined ? "–" : this._num(r.consumption_kwh_100km) + " kWh/100 km"}</td>
        <td class="hide-sm">${r.avg_speed_kmh === null || r.avg_speed_kmh === undefined ? "–" : this._num(r.avg_speed_kmh, 0) + " km/h"}</td>
        <td>${fmtDuration(r.duration_s)}</td>
        <td class="hide-sm">${r.start_odometer_km === null || r.start_odometer_km === undefined ? "–" : this._num(r.start_odometer_km, 0) + " km"}</td>
      </tr>`).join("");
    out.innerHTML = `
      <div class="summary">
        <div class="tile"><b>${tot.trips}</b><span>${t.trips} (${t.of} ${this._rows.length})</span></div>
        <div class="tile"><b>${this._num(tot.km)} km</b><span>${t.distance}</span></div>
        <div class="tile"><b>${this._num(tot.kwh)} kWh</b><span>${t.energyCol}</span></div>
        <div class="tile"><b>${tot.consumption === null ? "–" : this._num(tot.consumption)}</b><span>kWh/100 km</span></div>
        <div class="tile"><b>${fmtDuration(tot.seconds)}</b><span>${t.duration}</span></div>
      </div>
      <div class="card">${rows.length ? `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody>
        <tfoot><tr><td>${t.total}: ${tot.trips} ${t.trips}</td><td>${this._num(tot.km)} km</td><td>${this._num(tot.kwh)} kWh</td>
          <td>${tot.consumption === null ? "–" : this._num(tot.consumption) + " kWh/100 km"}</td>
          <td class="hide-sm">${tot.avgSpeed === null ? "–" : this._num(tot.avgSpeed, 0) + " km/h"}</td>
          <td>${fmtDuration(tot.seconds)}</td><td class="hide-sm"></td></tr></tfoot></table>`
        : `<div class="empty">${t.none}</div>`}</div>`;
    out.querySelectorAll("tbody tr").forEach((tr, i) => {
      const row = rows[i];
      if (this._showMap && mapTrips([row]).length) tr.classList.add("clickable");
      if (row.id === this._selected) tr.classList.add("selected");
      tr.addEventListener("click", () => {
        if (!this._showMap) return;
        this._selected = this._selected === row.id ? null : row.id;
        this._renderResults();
      });
    });
    this._renderMap(rows);
    out.querySelectorAll("thead th").forEach((th) =>
      th.addEventListener("click", () => {
        const key = th.dataset.key;
        this._sort = { key, dir: this._sort.key === key && this._sort.dir === "desc" ? "asc" : "desc" };
        this._renderResults();
      }));
  }

  async _makeTiles(L) {
    const attribution = "© <a href='https://www.openstreetmap.org/copyright'>OpenStreetMap</a> contributors";
    let token = null;
    try { token = (await this._hass.callWS({ type: "map_tiles/access_token" })).token; } catch { /* old HA */ }
    if (!token) {
      return L.tileLayer(`https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}${L.Browser.retina ? "@2x.png" : ".png"}`, {
        subdomains: "abcd", minZoom: 0, maxZoom: 20,
        attribution: attribution + ", © <a href='https://carto.com/attributions'>CARTO</a>",
      });
    }
    const layer = L.tileLayer(`${location.origin}/api/map_tiles/raster/{z}/{x}/{y}.png?token={token}`, {
      maxZoom: 20, maxNativeZoom: 19, attribution, token,
    });
    const refresh = async () => {
      try {
        layer.options.token = (await this._hass.callWS({ type: "map_tiles/access_token" })).token;
        layer.redraw();
      } catch { /* try again later */ }
    };
    setInterval(refresh, 20 * 60 * 1000); // tokens are short-lived
    let last = 0;
    layer.on("tileerror", () => { if (Date.now() - last > 30000) { last = Date.now(); refresh(); } });
    return layer;
  }

  async _renderMap(rows) {
    const box = this.shadowRoot.getElementById("mapbox");
    box.hidden = !this._showMap;
    if (!this._showMap) return;
    const t = this._t;
    const chosen = this._selected ? rows.filter((r) => r.id === this._selected) : rows;
    const trips = mapTrips(chosen);
    this.shadowRoot.getElementById("maphint").textContent = trips.length ? t.mapHint : t.noMap;
    let L;
    try { L = await loadLeaflet(); } catch { return; }
    const el = this.shadowRoot.getElementById("map");
    if (!this._map) {
      L.Icon.Default.prototype.options.imagePath = `${BASE}vendor/images/`;
      this._map = L.map(el, { worldCopyJump: true, attributionControl: false }).setView([52.1, 5.3], 7);
      // Keep the required map-data credit, drop Leaflet's own "Leaflet" prefix link.
      L.control.attribution({ prefix: false }).addTo(this._map);
      this._layer = L.layerGroup().addTo(this._map);
    }
    // Tiles come from Home Assistant itself: since 2026.11 its own map card uses the core
    // endpoint /api/map_tiles with a short-lived token from the websocket command
    // map_tiles/access_token. Older Home Assistant versions have no such endpoint, so there we
    // fall back to the CARTO tiles their map card used before.
    if (!this._tiles) {
      this._tiles = await this._makeTiles(L);
      this._tiles.addTo(this._map);
    }
    // Like HA's map card: the dark theme darkens the light tiles with a filter.
    this.classList.toggle("dark", !!this._hass?.themes?.darkMode);
    this._layer.clearLayers();
    for (const trip of trips) {
      if (trip.start && trip.stop) L.polyline([trip.start, trip.stop], { color: "#0097a7", weight: 3, opacity: 0.7, dashArray: "6 6" }).addTo(this._layer);
      if (trip.start) L.circleMarker(trip.start, { radius: 6, color: "#2e7d32", fillColor: "#43a047", fillOpacity: 1 }).bindTooltip(t.start).addTo(this._layer);
      if (trip.stop) L.marker(trip.stop).bindTooltip(t.stop).addTo(this._layer);
    }
    const bounds = boundsOf(trips);
    this._map.invalidateSize();
    if (bounds) this._map.fitBounds(bounds, { padding: [30, 30], maxZoom: 16 });
  }

  _export() {
    const blob = new Blob([csv(this._filtered())], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `trips-${localDay(new Date().toISOString(), this._tz)}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
}

customElements.define("stellantis-trips-panel", StellantisTripsPanel);
