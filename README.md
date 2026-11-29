# Stellantis Trips for Home Assistant

Keep the **complete trip history** of your Peugeot, Citroën, DS, Opel or Vauxhall
inside Home Assistant: every trip with distance, energy used, consumption and
average speed, browsable in a calendar, summarised in sensors and available as
data for your own dashboards and automations.

> Most Stellantis integrations only show the *last* trip. This one reads **all**
> trips from the Stellantis cloud and stores them in Home Assistant, so you can
> look back at any day.

*Nederlandse samenvatting onderaan.*

Tested with an Opel Mokka Electric (NL account). Other brands and countries use
the same API but are untested: reports are welcome.

## Features

- **Calendar per vehicle**: every trip is an event (`16.9 km · 3.0 kWh`) with
  consumption, duration and speed in the description. Use the standard calendar
  card to browse by day, week or month.
- **Full history**: the first run reads everything the API still has (since the
  car was linked to your account) and stores it in Home Assistant's own storage.
  Later runs only fetch what is new.
- **Trips panel**: a "Trips" entry in the sidebar with a table of **all** trips:
  sort on any column, filter by vehicle, date range, minimum distance, energy and
  text, see the totals of exactly the trips you selected, and export them as CSV.
- **Last known position**: a `device_tracker` per vehicle. By default it sits at the
  end point of the newest trip that has a location, so it only moves when a trip
  has been completed. Optionally it uses the car's **current position** from the
  Stellantis API, at the cost of one extra API call per vehicle on every update
  (falls back to the end of the newest trip if that call fails). Needs the
  coordinates option; the `position_source` attribute says which one you see.
- **Map in the panel** (off by default): click a trip to see start and end on a
  map, or see all trips of your current filter at once. Leaflet is bundled. The map
  tiles come from Home Assistant's own map service (the one its map card uses since
  2026.11, so your browser only talks to Home Assistant); on older versions they
  come from CARTO (OpenStreetMap data). The API only gives start and end points,
  not the route.
- **Sensors**: last trip distance, consumption and end time; distance, energy,
  consumption and number of trips over the last 30 days; totals; and a
  diagnostic "last successful update".
- **Data as a service**: `stellantis_trips.get_trips` returns the stored trips
  for a date range, for scripts, templates and notifications.
- **Stays available**: a temporary API problem never makes your history
  disappear; entities keep their data and the diagnostic sensor shows how fresh
  it is.
- **Privacy first**: coordinates are **not** stored unless you enable it in the
  options (the map and tracker are off too). Diagnostics redact tokens, VINs and coordinates.

## Installation

1. In Home Assistant open **Settings → Marketplace** (HACS on versions before
   2026.11), use **Add from link** and add this repository
   (`https://github.com/homelan-eu/ha-stellantis-trips`, category *Integration*).
2. Install **Stellantis Trips** and restart Home Assistant.
3. **Settings → Devices & services → Add integration → Stellantis Trips**.

Requires Home Assistant 2025.11 or newer.

## Logging in

Stellantis offers no public API for owners, so the integration logs in the same
way the mobile app does. **Your password never reaches Home Assistant or any
third party**: you log in on the official Stellantis page in your own browser and
paste one short-lived code.

The setup screen walks you through it (desktop browser, developer tools):

1. Open the login link shown in the setup screen, press **F12**, open the
   **Network** tab and enable **Preserve log**.
2. Log in and click the last confirm button. Nothing visible happens: the browser
   cannot open the `mymopsdk://` style link of the app. That is expected.
3. In the **Console** tab, expand the message *"Failed to launch '<URL>' because
   the scheme does not have a registered handler"* and copy the last line that
   looks like `…://oauth2redirect/…?code=…`.
4. Paste it into the setup screen within a few minutes. The code works **once**.

Tips: if the confirm button seems to do nothing, check the Console: the link is
usually there anyway. A privacy-blocking browser extension can break the login
page; try a private window or another browser.

Stellantis rotates the refresh token every time it is used, and the integration
saves the new one immediately. If the login ever expires, Home Assistant starts
the normal *re-authentication* flow and you repeat the steps above.

## Entities (per vehicle)

| Entity | Description |
|---|---|
| `calendar.<vehicle>_trips` | All trips as calendar events |
| `device_tracker.<vehicle>_last_known_position` | End of the newest trip with a location (needs the coordinates option) |
| `sensor.<vehicle>_last_trip_distance` | km, with the trip's details as attributes |
| `sensor.<vehicle>_last_trip_consumption` | kWh/100 km |
| `sensor.<vehicle>_last_trip_ended` | timestamp |
| `sensor.<vehicle>_distance_30_days` | km |
| `sensor.<vehicle>_energy_used_30_days` | kWh |
| `sensor.<vehicle>_consumption_30_days` | kWh/100 km (only trips that report energy) |
| `sensor.<vehicle>_trips_30_days`, `…_trips_stored`, `…_distance_stored` | counts and totals |
| `sensor.<vehicle>_last_successful_update` | diagnostic |

## Services

- `stellantis_trips.refresh`: check for new trips now. `full: true` re-reads the
  complete history.
- `stellantis_trips.get_trips`: returns stored trips of a calendar entity,
  newest last. Fields: `start_date_time`, `end_date_time`, `limit`.

Example: distance driven yesterday, in a script.

```yaml
- action: stellantis_trips.get_trips
  target:
    entity_id: calendar.opel_012345_trips
  data:
    start_date_time: "{{ (now() - timedelta(days=1)).replace(hour=0, minute=0, second=0) }}"
    end_date_time: "{{ now().replace(hour=0, minute=0, second=0) }}"
  response_variable: yesterday
- action: notify.notify
  data:
    message: >
      {{ yesterday['calendar.opel_012345_trips'].trips | sum(attribute='distance_km') | round(1) }} km
```

## Options

- **Update interval** (default 30 minutes, minimum 15).
- **Store start and stop coordinates** (default off). Only applies to trips fetched
  afterwards; run `stellantis_trips.refresh` with `full: true` to re-read older trips.
- **Show the Trips panel in the sidebar** (default on).
- Only when coordinates are stored, a second screen appears with:
  - **Show a map in the Trips panel** (default off).
  - **Use the car's current position** (default off): one extra API call per vehicle
    on every update.

## Good to know

- The API only has trips from the moment the car was linked to your account.
- Maximum speed is not filled in by the API for the car it was tested with and is
  therefore not exposed. Some trips have no energy value; they count for distance
  but not for consumption averages.
- The battery level is not part of the trip data. This integration is
  complementary to integrations that show live status.
- Plug-in hybrids and combustion cars: trips and distances work; fuel use is kept
  in the raw `consumptions` list of each stored trip but not turned into sensors
  yet.
- This relies on an **unofficial** API. It can change without notice.

## Roadmap

- Long-term statistics for distance and energy per trip, for the Energy dashboard
- Sensors for fuel use of hybrid and combustion cars

## Credits and disclaimer

The OAuth settings of the official apps and knowledge of the endpoints come from
[andreadegiovine/homeassistant-stellantis-vehicles](https://github.com/andreadegiovine/homeassistant-stellantis-vehicles)
(MIT) and [flobz/psa_car_controller](https://github.com/flobz/psa_car_controller).
See [NOTICE](NOTICE). Not affiliated with Stellantis or any of its brands.
Use at your own risk.

## Nederlands

Slaat **alle ritten** van je Peugeot, Citroën, DS, Opel of Vauxhall op in Home
Assistant, met afstand, verbruik en snelheid. Je ziet ze in een zijbalk-paneel "Ritten" (tabel met alle ritten, sorteren, filteren,
totalen van de selectie, CSV-export), in een kalender (elke
rit is een afspraak), in sensoren (laatste rit, laatste 30 dagen, totalen) en als
gegevens via `stellantis_trips.get_trips`. Je wachtwoord komt nooit in Home
Assistant: je logt in op de officiële pagina in je eigen browser en plakt één
kortdurende code (zie "Logging in"). Locaties worden standaard niet bewaard; met de opties kun je ze bewaren, een
"laatst bekende positie" krijgen en een kaart in het paneel tonen (standaard uit).
Gebaseerd op een onofficiële API; getest met een Opel Mokka Electric.

## Development

```bash
pip install -r requirements_test.txt
pytest
node --test tests/js/logic.test.mjs   # panel logic (Node 22)
```

The panel is plain JavaScript without a build step
(`custom_components/stellantis_trips/frontend/`); the filter, sort and totals logic
lives in `trips-logic.js` so it can be tested without a browser. The icon is
generated by `python tools/make_icon.py`.

The trip and API logic (`trips.py`, `api.py`) has no Home Assistant dependency
and is tested separately from the integration itself.
