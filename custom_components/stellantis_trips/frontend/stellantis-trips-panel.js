import { applyFilters, sortRows, totals, flatten, fmtDuration, localDay, csv } from "./trips-logic.js";

const TEXT = {
  en: {
    title: "Trips", vehicle: "Vehicle", all: "All", from: "From", to: "To", minKm: "Min. km",
    energy: "Energy", any: "Any", withE: "With energy", withoutE: "Without energy",
    search: "Search", reset: "Reset", export: "Export CSV", loading: "Loading…",
    none: "No trips match these filters.", error: "Could not load trips.",
    date: "Date", time: "Time", distance: "Distance", energyCol: "Energy",
    consumption: "Consumption", speed: "Speed", duration: "Duration", odometer: "Odometer",
    total: "Selection", trips: "trips", of: "of",
  },
  nl: {
    title: "Ritten", vehicle: "Voertuig", all: "Alle", from: "Van", to: "Tot", minKm: "Min. km",
    energy: "Energie", any: "Alles", withE: "Met energie", withoutE: "Zonder energie",
    search: "Zoeken", reset: "Wissen", export: "Exporteer CSV", loading: "Laden…",
    none: "Geen ritten voldoen aan deze filters.", error: "Ritten laden mislukt.",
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
      const res = await this._hass.callWS({ type: "stellantis_trips/get_trips" });
      this._vehicles = res.vehicles;
      this._rows = flatten(res.vehicles);
      this._state = "ready";
    } catch (e) {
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
      root.innerHTML = `<style>${STYLE}</style>
        <header><button class="menu" id="menu" aria-label="menu">☰</button><h1 id="title"></h1>
          <button class="btn" id="export"></button></header>
        <main><div class="filters" id="filters"></div><div id="results"></div></main>`;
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
    out.querySelectorAll("thead th").forEach((th) =>
      th.addEventListener("click", () => {
        const key = th.dataset.key;
        this._sort = { key, dir: this._sort.key === key && this._sort.dir === "desc" ? "asc" : "desc" };
        this._renderResults();
      }));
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
