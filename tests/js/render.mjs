// Renders the panel with a mock `hass` in headless Chromium: screenshots + behaviour checks.
import { chromium } from "playwright";
import http from "node:http";
import { readFileSync } from "node:fs";
import { join, extname } from "node:path";

const root = "/work/custom_components/stellantis_trips/frontend";
const mime = { ".js": "text/javascript", ".html": "text/html", ".css": "text/css", ".png": "image/png" };
const server = http.createServer((req, res) => {
  const path = req.url === "/" ? "/index.html" : req.url.split("?")[0];
  try {
    const data = readFileSync(path === "/index.html" ? "/work/tests/js/index.html" : path === "/blank.html" ? "/work/tests/js/blank.html" : join(root, path));
    res.writeHead(200, { "content-type": mime[extname(path)] || "text/plain" });
    res.end(data);
  } catch { res.writeHead(404); res.end(); }
});
await new Promise((r) => server.listen(8765, r));

const trips = [];
let odo = 21000;
for (let i = 0; i < 40; i++) {
  const day = 1 + (i % 28);
  const km = 3 + ((i * 7) % 45);
  odo += km;
  trips.push({ id: `t${i}`, started_at: `2026-11-${String(day).padStart(2, "0")}T${String(7 + (i % 11)).padStart(2, "0")}:15:00+00:00`,
    stopped_at: `2026-11-${String(day).padStart(2, "0")}T${String(7 + (i % 11)).padStart(2, "0")}:45:00+00:00`,
    start_lat: 52.30 + (i % 7) * 0.01, start_lon: 4.85 + (i % 5) * 0.01, ...(i % 4 === 0 ? {} : { end_lat: 52.32 + (i % 6) * 0.01, end_lon: 4.88 + (i % 3) * 0.01 }), distance_km: km, energy_wh: i % 9 === 0 ? null : km * (150 + (i % 5) * 12), duration_s: 1800,
    consumption_kwh_100km: i % 9 === 0 ? null : 15 + (i % 5) * 1.2, avg_speed_kmh: 20 + (i % 6) * 8, start_odometer_km: odo });
}
const answer = { vehicles: [{ id: "v1", name: "Opel 012345", trips }], show_map: true };
const noMapAnswer = { ...answer, show_map: false };
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==", "base64");

const browser = await chromium.launch();
const fails = [];
const check = (c, m) => { if (!c) { fails.push(m); console.log("FAIL", m); } else console.log("ok  ", m); };
for (const [lang, scheme] of [["nl", "light"], ["en", "dark"]]) {
  const page = await browser.newPage({ viewport: { width: 1100, height: 800 }, colorScheme: scheme });
  const errors = [];
  const tileUrls = [];
  const helperUrls = [];
  page.on("request", (rq) => /trips-logic|leaflet\.(js|css)/.test(rq.url()) && helperUrls.push(rq.url()));
  page.on("request", (rq) => /tile|basemaps/.test(rq.url()) && tileUrls.push(rq.url()));
  await page.route("**/api/map_tiles/**", (route) => route.fulfill({ contentType: "image/png", body: PNG }));
  await page.route("**/*.basemaps.cartocdn.com/**", (route) => route.fulfill({ contentType: "image/png", body: PNG }));
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await page.goto("http://localhost:8765/");
  await page.evaluate(async ({ answer, lang, scheme }) => {
    const el = document.createElement("stellantis-trips-panel");
    document.body.appendChild(el);
    window.__toggled = 0;
    el.addEventListener("hass-toggle-menu", () => window.__toggled++);
    el.hass = { language: lang, locale: { language: lang }, themes: { darkMode: scheme === "dark" }, config: { time_zone: "Europe/Amsterdam" },
      callWS: async (m) => { if (m.type === "map_tiles/access_token") return { token: "TESTTOKEN" }; if (m.type !== "stellantis_trips/get_trips") throw new Error("bad"); return answer; } };
    el.narrow = false;
  }, { answer, lang, scheme });
  await page.waitForFunction(() => document.querySelector("stellantis-trips-panel").shadowRoot.querySelectorAll("tbody tr").length > 0);
  const q = (sel) => page.evaluate((s) => [...document.querySelector("stellantis-trips-panel").shadowRoot.querySelectorAll(s)].map((e) => e.textContent.trim()), sel);
  const rowCount = async () => (await q("tbody tr")).length;
  check((await rowCount()) === 40, `${lang}: 40 rows`);
  check((await q("h1"))[0] === (lang === "nl" ? "Ritten" : "Trips"), `${lang}: title`);
  await page.screenshot({ path: `/out/panel-${lang}-${scheme}.png` });
  check(tileUrls.length > 0 && tileUrls.every((u) => new URL(u).pathname.startsWith("/api/map_tiles/raster/") && u.includes("token=TESTTOKEN")), `${lang}: tiles come from HA's own tile endpoint with its token (${tileUrls.length})`);
  check(tileUrls.every((u) => !u.includes("cartocdn") && !u.includes("openstreetmap.org")), `${lang}: no external tile servers`);
  check((await page.evaluate(() => getComputedStyle(document.querySelector("stellantis-trips-panel").shadowRoot.querySelector(".leaflet-tile-pane")).filter !== "none")) === (scheme === "dark"), `${lang}/${scheme}: dark theme filters the tiles`);
  const credit = await page.evaluate(() => document.querySelector("stellantis-trips-panel").shadowRoot.querySelector(".leaflet-control-attribution")?.textContent || "");
  check(credit.includes("OpenStreetMap") && !credit.includes("Leaflet"), `${lang}: map credit shows OpenStreetMap but no "Leaflet" prefix (${credit.trim()})`);
  check(helperUrls.length >= 2 && helperUrls.every((u) => u.includes("?v=9.9.9")), `${lang}: helper files carry the version (${helperUrls.length})`);
  // map: markers appear, selecting a trip narrows it, clicking again restores
  await page.waitForFunction(() => document.querySelector("stellantis-trips-panel").shadowRoot.querySelectorAll(".leaflet-marker-icon, .leaflet-interactive").length > 0);
  const marks = () => page.evaluate(() => document.querySelector("stellantis-trips-panel").shadowRoot.querySelectorAll(".leaflet-marker-icon, path.leaflet-interactive").length);
  const all = await marks();
  check(all > 10, `${lang}: map shows the selection (${all} shapes)`);
  await page.evaluate(() => document.querySelector("stellantis-trips-panel").shadowRoot.querySelectorAll("tbody tr")[1].click());
  await page.waitForTimeout(300);
  const one = await marks();
  check(one > 0 && one <= 3, `${lang}: selected trip alone on map (${one} shapes)`);
  await page.screenshot({ path: `/out/panel-map-${lang}-${scheme}.png` });
  await page.evaluate(() => document.querySelector("stellantis-trips-panel").shadowRoot.querySelectorAll("tbody tr")[1].click());
  await page.waitForTimeout(300);
  check((await marks()) === all, `${lang}: clicking again restores the whole selection`);
  // sort by distance twice
  await page.evaluate(() => [...document.querySelector("stellantis-trips-panel").shadowRoot.querySelectorAll("thead th")][1].click());
  let firsts = (await q("tbody tr td:nth-child(2)")).map((s) => parseFloat(s.replace(",", ".")));
  check(firsts[0] >= firsts[1] && firsts[1] >= firsts[firsts.length - 1], `${lang}: sort desc by distance`);
  await page.evaluate(() => [...document.querySelector("stellantis-trips-panel").shadowRoot.querySelectorAll("thead th")][1].click());
  firsts = (await q("tbody tr td:nth-child(2)")).map((s) => parseFloat(s.replace(",", ".")));
  check(firsts[0] <= firsts[1], `${lang}: sort asc by distance`);
  // filter: min km 30 and typing keeps focus
  await page.evaluate(() => { const i = document.querySelector("stellantis-trips-panel").shadowRoot.getElementById("f-min"); i.focus(); i.value = "30"; i.dispatchEvent(new Event("input")); });
  const n = await rowCount();
  check(n > 0 && n < 40, `${lang}: min km filter reduces rows (${n})`);
  check(await page.evaluate(() => document.querySelector("stellantis-trips-panel").shadowRoot.activeElement?.id === "f-min"), `${lang}: input keeps focus`);
  const footer = (await q("tfoot td"))[0];
  check(footer.includes(String(n)), `${lang}: footer total counts selection (${footer})`);
  // no results
  await page.evaluate(() => { const i = document.querySelector("stellantis-trips-panel").shadowRoot.getElementById("f-min"); i.value = "999"; i.dispatchEvent(new Event("input")); });
  check((await q(".empty")).length === 1, `${lang}: empty state`);
  await page.evaluate(() => document.querySelector("stellantis-trips-panel").shadowRoot.getElementById("f-reset").click());
  check((await rowCount()) === 40, `${lang}: reset restores all`);
  await page.evaluate(() => document.querySelector("stellantis-trips-panel").shadowRoot.getElementById("menu").click());
  check((await page.evaluate(() => window.__toggled)) === 1, `${lang}: menu button fires hass-toggle-menu`);
  check(errors.length === 0, `${lang}: no console errors ${errors.join("|")}`);
  await page.close();
}
// map switched off: no map box, no leaflet request
const off = await browser.newPage({ viewport: { width: 1100, height: 700 } });
const leafletRequests = [];
off.on("request", (rq) => rq.url().includes("leaflet.js") && leafletRequests.push(rq.url()));
await off.goto("http://localhost:8765/");
await off.evaluate(async (answer) => {
  const el = document.createElement("stellantis-trips-panel"); document.body.appendChild(el);
  el.hass = { language: "en", locale: { language: "en" }, config: { time_zone: "Europe/Amsterdam" }, callWS: async () => answer };
}, noMapAnswer);
await off.waitForFunction(() => document.querySelector("stellantis-trips-panel").shadowRoot.querySelectorAll("tbody tr").length > 0);
check(await off.evaluate(() => document.querySelector("stellantis-trips-panel").shadowRoot.getElementById("mapbox").hidden), "map hidden when option is off");
check(leafletRequests.length === 0, "leaflet not even loaded when map is off");
// HA-like loading: import the module, create the element at once, hand it hass in the same tick
const race = await browser.newPage({ viewport: { width: 1100, height: 700 } });
const raceErrors = [];
race.on("pageerror", (e) => raceErrors.push(String(e)));
await race.goto("http://localhost:8765/blank.html");
await race.evaluate(async (answer) => {
  await import("/stellantis-trips-panel.js?v=1.2.3");
  const el = document.createElement("stellantis-trips-panel");
  el.hass = { language: "nl", locale: { language: "nl" }, config: { time_zone: "Europe/Amsterdam" }, callWS: async () => answer };
  el.narrow = false; el.route = {}; el.panel = {};
  document.body.appendChild(el);
}, noMapAnswer);
await race.waitForFunction(() => document.querySelector("stellantis-trips-panel")?.shadowRoot?.querySelectorAll("tbody tr").length > 0, null, { timeout: 5000 });
check(raceErrors.length === 0, "module import then immediate element creation renders (no black panel)");
// old HA without map_tiles: falls back to carto
const old = await browser.newPage({ viewport: { width: 1100, height: 700 } });
const oldTiles = [];
old.on("request", (rq) => /tile|basemaps/.test(rq.url()) && oldTiles.push(rq.url()));
await old.route("**/*.basemaps.cartocdn.com/**", (route) => route.fulfill({ contentType: "image/png", body: PNG }));
await old.goto("http://localhost:8765/");
await old.evaluate(async (answer) => {
  const el = document.createElement("stellantis-trips-panel"); document.body.appendChild(el);
  el.hass = { language: "en", locale: { language: "en" }, config: { time_zone: "Europe/Amsterdam" },
    callWS: async (m) => { if (m.type === "map_tiles/access_token") throw new Error("unknown command"); return answer; } };
}, answer);
await old.waitForFunction(() => document.querySelector("stellantis-trips-panel").shadowRoot.querySelectorAll(".leaflet-tile").length > 0);
check(oldTiles.length > 0 && oldTiles.every((u) => u.includes("basemaps.cartocdn.com")), "old HA without map_tiles falls back to carto");
// mobile + error state
const m = await browser.newPage({ viewport: { width: 390, height: 800 } });
await m.goto("http://localhost:8765/");
await m.evaluate(async (answer) => {
  const el = document.createElement("stellantis-trips-panel"); document.body.appendChild(el);
  el.hass = { language: "nl", locale: { language: "nl" }, config: { time_zone: "Europe/Amsterdam" }, callWS: async () => answer };
}, answer);
await m.waitForFunction(() => document.querySelector("stellantis-trips-panel").shadowRoot.querySelectorAll("tbody tr").length > 0);
await m.screenshot({ path: "/out/panel-mobile.png" });
const e = await browser.newPage();
await e.goto("http://localhost:8765/");
await e.evaluate(async () => {
  const el = document.createElement("stellantis-trips-panel"); document.body.appendChild(el);
  el.hass = { language: "en", config: {}, callWS: async () => { throw new Error("x"); } };
});
await e.waitForFunction(() => document.querySelector("stellantis-trips-panel").shadowRoot.querySelector(".state")?.textContent.includes("Could not"));
check(true, "error state shown");
await browser.close(); server.close();
if (fails.length) { console.log(fails.length, "failures"); process.exit(1); }
