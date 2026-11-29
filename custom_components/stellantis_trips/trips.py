"""Pure trip logic: normalising, merging and summarising. No Home Assistant imports."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from math import asin, cos, radians, sin, sqrt
from typing import Any

Trip = dict[str, Any]
TripStore = dict[str, Trip]  # trip id -> trip


def parse_dt(value: str | None) -> datetime | None:
    """Parse an ISO timestamp (``Z`` or offset) into an aware UTC datetime."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _coords(position: dict[str, Any] | None) -> tuple[float, float] | None:
    try:
        lon, lat = position["geometry"]["coordinates"][:2]  # type: ignore[index]
        return float(lat), float(lon)
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def normalize_trip(raw: dict[str, Any], store_locations: bool = False) -> Trip | None:
    """Reduce an API trip to the fields we keep. ``None`` if unusable."""
    trip_id = raw.get("id")
    started = parse_dt(raw.get("startedAt"))
    if not trip_id or started is None:
        return None

    stopped = parse_dt(raw.get("stoppedAt"))
    distance = raw.get("distance")
    consumptions = [
        {
            "type": c.get("type"),
            "consumption": c.get("consumption"),
            "avg_consumption": c.get("avgConsumption"),
        }
        for c in raw.get("energyConsumptions") or []
        if isinstance(c, dict)
    ]
    electric = next((c for c in consumptions if c["type"] == "Electric"), None)
    energy_wh = electric["consumption"] if electric else None
    try:
        distance = float(distance) if distance is not None else None
    except (TypeError, ValueError):
        distance = None
    try:
        energy_wh = float(energy_wh) if energy_wh is not None else None
    except (TypeError, ValueError):
        energy_wh = None

    per_100 = None
    if energy_wh is not None and distance and distance > 0:
        per_100 = round(energy_wh / distance / 10, 2)  # Wh / km * 100 / 1000

    duration = raw.get("duration")
    if duration is None and stopped is not None:
        duration = int((stopped - started).total_seconds())

    trip: Trip = {
        "id": trip_id,
        "started_at": started.isoformat(),
        "stopped_at": stopped.isoformat() if stopped else None,
        "duration_s": duration,
        "distance_km": distance,
        "energy_wh": energy_wh,
        "consumption_kwh_100km": per_100,
        "avg_speed_kmh": (raw.get("kinetic") or {}).get("avgSpeed"),
        "start_odometer_km": raw.get("startMileage"),
        "done": bool(raw.get("done", stopped is not None)),
        "updated_at": raw.get("updatedAt") or raw.get("createdAt"),
        "consumptions": consumptions,
    }
    if store_locations:
        start = _coords(raw.get("startPosition"))
        stop = _coords(raw.get("stopPosition"))
        if start:
            trip["start_lat"], trip["start_lon"] = start
        if stop:
            trip["stop_lat"], trip["stop_lon"] = stop
    return trip


def merge_trips(store: TripStore, incoming: list[Trip]) -> tuple[int, int]:
    """Merge normalised trips into ``store`` in place -> (added, updated)."""
    added = updated = 0
    for trip in incoming:
        existing = store.get(trip["id"])
        if existing is None:
            store[trip["id"]] = trip
            added += 1
        elif existing != trip and (
            not existing.get("done")
            or (trip.get("updated_at") or "") >= (existing.get("updated_at") or "")
        ):
            store[trip["id"]] = trip
            updated += 1
    return added, updated


def latest_started(store: TripStore) -> datetime | None:
    starts = [d for d in (parse_dt(t["started_at"]) for t in store.values()) if d is not None]
    return max(starts) if starts else None


def sorted_trips(store: TripStore) -> list[Trip]:
    return sorted(store.values(), key=lambda t: t["started_at"])


def trip_window(trip: Trip) -> tuple[datetime, datetime]:
    """Start and end of a trip (end is estimated if the trip is unfinished)."""
    start = parse_dt(trip["started_at"]) or datetime.now(UTC)
    end = parse_dt(trip.get("stopped_at"))
    if end is None:
        seconds = trip.get("duration_s") or 60
        end = start + timedelta(seconds=max(int(seconds), 60))
    return start, end


def trips_between(store: TripStore, start: datetime, end: datetime) -> list[Trip]:
    """Trips overlapping [start, end)."""
    result = []
    for trip in sorted_trips(store):
        t_start, t_end = trip_window(trip)
        if t_end > start and t_start < end:
            result.append(trip)
    return result


def event_fields(trip: Trip) -> tuple[str, str]:
    """(summary, description) for a calendar entry."""
    parts = []
    if trip.get("distance_km") is not None:
        parts.append(f"{trip['distance_km']:.1f} km")
    if trip.get("energy_wh") is not None:
        parts.append(f"{trip['energy_wh'] / 1000:.1f} kWh")
    summary = " · ".join(parts) or "Trip"
    lines = []
    if trip.get("consumption_kwh_100km") is not None:
        lines.append(f"Consumption: {trip['consumption_kwh_100km']:.1f} kWh/100 km")
    if trip.get("avg_speed_kmh") is not None:
        lines.append(f"Average speed: {trip['avg_speed_kmh']:.0f} km/h")
    if trip.get("duration_s"):
        lines.append(f"Duration: {round(trip['duration_s'] / 60)} min")
    if trip.get("start_odometer_km") is not None:
        lines.append(f"Odometer at start: {trip['start_odometer_km']:.1f} km")
    if not trip.get("done"):
        lines.append("Trip in progress or not yet complete")
    return summary, "\n".join(lines)


# The API very often reports the *start* position again as the stop position of a trip (also for
# trips of 30 km), and sometimes a point halfway. The start position of the next trip is where the
# car really stood, so that is what the end point is derived from.
SAME_PLACE_M = 150
SHORT_TRIP_KM = 0.5


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    p1, p2 = radians(lat1), radians(lat2)
    a = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * asin(sqrt(a))


def _point(trip: Trip, prefix: str) -> tuple[float, float] | None:
    lat, lon = trip.get(f"{prefix}_lat"), trip.get(f"{prefix}_lon")
    return (lat, lon) if lat is not None and lon is not None else None


def trip_end(ordered: list[Trip], index: int) -> tuple[float, float, str] | None:
    """Best known end point of ``ordered[index]`` -> (lat, lon, source) or None.

    ``next_start``: where the next trip began. ``reported``: the API's stop position, only
    trusted when it differs from the start (or the trip was very short).
    """
    trip = ordered[index]
    if index + 1 < len(ordered):
        following = _point(ordered[index + 1], "start")
        if following:
            return (*following, "next_start")
    start, stop = _point(trip, "start"), _point(trip, "stop")
    if stop is None:
        return None
    if start is not None and distance_m(*start, *stop) < SAME_PLACE_M:
        km = trip.get("distance_km")
        if km is not None and km >= SHORT_TRIP_KM:
            return None  # a real trip that "ended where it started": the API copied the start
    return (*stop, "reported")


def annotate_ends(trips: list[Trip], live: dict[str, Any] | None = None) -> list[Trip]:
    """Copies of the (sorted) trips with ``end_lat``, ``end_lon`` and ``end_source``.

    ``live`` is the car's current position (optional). The newest trip has no next trip to take
    its end from, so when it is finished the car's current position is its end point.
    """
    result = []
    for index, trip in enumerate(trips):
        end = trip_end(trips, index)
        if live and index == len(trips) - 1 and trip.get("done"):
            end = (live["latitude"], live["longitude"], "live")
        result.append(
            {
                **trip,
                "end_lat": end[0] if end else None,
                "end_lon": end[1] if end else None,
                "end_source": end[2] if end else None,
            }
        )
    return result


def parse_status_position(body: dict[str, Any] | None) -> dict[str, Any] | None:
    """Current position from a vehicle status answer (GeoJSON ``lastPosition``)."""
    position = (body or {}).get("lastPosition")
    if not isinstance(position, dict):
        return None
    try:
        lon, lat = position["geometry"]["coordinates"][:2]
        lat, lon = float(lat), float(lon)
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    updated = parse_dt((position.get("properties") or {}).get("updatedAt"))
    return {
        "latitude": lat,
        "longitude": lon,
        "at": updated.isoformat() if updated else None,
        "source": "live",
    }


def last_position(store: TripStore) -> dict[str, Any] | None:
    """Where the car was last known to be: the newest trip end point that can be trusted."""
    ordered = sorted_trips(store)
    for index in range(len(ordered) - 1, -1, -1):
        end = trip_end(ordered, index)
        if end:
            trip = ordered[index]
            return {
                "latitude": end[0],
                "longitude": end[1],
                "at": trip.get("stopped_at") or trip["started_at"],
                "source": "last_trip",
            }
    return None


def _sum(trips: list[Trip], key: str) -> float:
    return sum(t[key] for t in trips if t.get(key) is not None)


def summarize(
    store: TripStore, now: datetime | None = None, live: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Aggregate numbers for the sensors."""
    now = now or datetime.now(UTC)
    ordered = sorted_trips(store)
    window = [t for t in ordered if (parse_dt(t["started_at"]) or now) >= now - timedelta(days=30)]
    # consumption needs both energy and distance from the *same* trips
    measured = [t for t in window if t.get("energy_wh") is not None and t.get("distance_km")]
    energy_30d = _sum(measured, "energy_wh") / 1000
    dist_measured = _sum(measured, "distance_km")
    return {
        "last": ordered[-1] if ordered else None,
        "position": live or last_position(store),
        "trips_total": len(ordered),
        "distance_total_km": round(_sum(ordered, "distance_km"), 1),
        "trips_30d": len(window),
        "distance_30d_km": round(_sum(window, "distance_km"), 1),
        "energy_30d_kwh": round(_sum(window, "energy_wh") / 1000, 2),
        "consumption_30d_kwh_100km": (
            round(energy_30d / dist_measured * 100, 2) if dist_measured > 0 else None
        ),
    }
