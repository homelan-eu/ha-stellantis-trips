"""Tests for the pure trip logic."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from typing import ClassVar

from support import load, raw_trip

trips = load("trips")


class NormalizeTests(unittest.TestCase):
    def test_basic_fields_and_consumption(self):
        trip = trips.normalize_trip(raw_trip(29))
        self.assertEqual(trip["distance_km"], 16.9)
        self.assertEqual(trip["energy_wh"], 3280.0)
        # 3280 Wh over 16.9 km = 19.4 kWh/100 km (matches the API's own avg)
        self.assertEqual(trip["consumption_kwh_100km"], 19.41)
        self.assertEqual(trip["started_at"], "2026-11-29T09:25:08+00:00")
        self.assertTrue(trip["done"])

    def test_no_locations_by_default(self):
        trip = trips.normalize_trip(raw_trip(29))
        self.assertNotIn("start_lat", trip)

    def test_locations_when_enabled(self):
        trip = trips.normalize_trip(raw_trip(29), store_locations=True)
        self.assertEqual((trip["start_lat"], trip["start_lon"]), (52.3731, 4.8926))

    def test_missing_consumption_is_none_not_zero(self):
        raw = raw_trip(26)
        raw["energyConsumptions"] = [{"type": "Electric", "avgConsumption": 0.0}]
        trip = trips.normalize_trip(raw)
        self.assertIsNone(trip["energy_wh"])
        self.assertIsNone(trip["consumption_kwh_100km"])

    def test_no_energy_list_at_all(self):
        raw = raw_trip(26)
        del raw["energyConsumptions"]
        self.assertIsNone(trips.normalize_trip(raw)["energy_wh"])

    def test_unusable_trips_are_dropped(self):
        self.assertIsNone(trips.normalize_trip({"startedAt": "2026-11-01T00:00:00Z"}))
        self.assertIsNone(trips.normalize_trip({"id": "x", "startedAt": "garbage"}))

    def test_zero_distance_gives_no_division_error(self):
        trip = trips.normalize_trip(raw_trip(5, distance=0.0))
        self.assertIsNone(trip["consumption_kwh_100km"])

    def test_unfinished_trip(self):
        raw = raw_trip(5, stoppedAt=None, done=False)
        trip = trips.normalize_trip(raw)
        self.assertFalse(trip["done"])
        start, end = trips.trip_window(trip)
        self.assertGreater(end, start)


class MergeTests(unittest.TestCase):
    def test_add_then_dedupe(self):
        store = {}
        batch = [trips.normalize_trip(raw_trip(n)) for n in (1, 2, 3)]
        self.assertEqual(trips.merge_trips(store, batch), (3, 0))
        self.assertEqual(trips.merge_trips(store, batch), (0, 0))
        self.assertEqual(len(store), 3)

    def test_unfinished_trip_gets_completed_later(self):
        store = {}
        part = trips.normalize_trip(raw_trip(5, stoppedAt=None, done=False, distance=2.0))
        trips.merge_trips(store, [part])
        full = trips.normalize_trip(raw_trip(5))
        self.assertEqual(trips.merge_trips(store, [full]), (0, 1))
        self.assertTrue(store["trip-005"]["done"])
        self.assertEqual(store["trip-005"]["distance_km"], 16.9)

    def test_older_version_does_not_overwrite_newer(self):
        store = {}
        new = trips.normalize_trip(raw_trip(5, updatedAt="2026-11-05T12:00:00Z"))
        old = trips.normalize_trip(raw_trip(5, updatedAt="2026-11-05T10:00:00Z", distance=9.9))
        trips.merge_trips(store, [new])
        self.assertEqual(trips.merge_trips(store, [old]), (0, 0))
        self.assertEqual(store["trip-005"]["distance_km"], 16.9)

    def test_latest_started(self):
        store = {}
        trips.merge_trips(store, [trips.normalize_trip(raw_trip(n)) for n in (3, 9, 4)])
        self.assertEqual(trips.latest_started(store).day, 9)
        self.assertIsNone(trips.latest_started({}))


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.store = {}
        trips.merge_trips(self.store, [trips.normalize_trip(raw_trip(n)) for n in (10, 11, 12)])

    def test_trips_between(self):
        start = datetime(2026, 11, 11, tzinfo=UTC)
        end = datetime(2026, 11, 12, tzinfo=UTC)
        found = trips.trips_between(self.store, start, end)
        self.assertEqual([t["id"] for t in found], ["trip-011"])

    def test_overlapping_edge_trip_is_included(self):
        # query window starts in the middle of the trip
        start = datetime(2026, 11, 11, 9, 30, tzinfo=UTC)
        end = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        self.assertEqual(len(trips.trips_between(self.store, start, end)), 1)

    def test_event_fields(self):
        summary, description = trips.event_fields(self.store["trip-010"])
        self.assertEqual(summary, "16.9 km · 3.3 kWh")
        self.assertIn("19.4 kWh/100 km", description)
        self.assertIn("18 min", description)

    def test_event_fields_without_energy(self):
        raw = raw_trip(3)
        raw["energyConsumptions"] = []
        summary, _ = trips.event_fields(trips.normalize_trip(raw))
        self.assertEqual(summary, "16.9 km")


class SummaryTests(unittest.TestCase):
    def test_empty(self):
        summary = trips.summarize({})
        self.assertIsNone(summary["last"])
        self.assertEqual(summary["trips_total"], 0)
        self.assertIsNone(summary["consumption_30d_kwh_100km"])

    def test_thirty_day_window_and_consumption(self):
        now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
        store = {}
        old = raw_trip(1, startedAt="2026-09-01T08:00:00Z", stoppedAt="2026-09-01T08:30:00Z")
        trips.merge_trips(
            store,
            [trips.normalize_trip(old)] + [trips.normalize_trip(raw_trip(n)) for n in (20, 21)],
        )
        summary = trips.summarize(store, now)
        self.assertEqual(summary["trips_total"], 3)
        self.assertEqual(summary["trips_30d"], 2)
        self.assertEqual(summary["distance_30d_km"], 33.8)
        self.assertEqual(summary["energy_30d_kwh"], 6.56)
        self.assertEqual(summary["consumption_30d_kwh_100km"], 19.41)
        self.assertEqual(summary["last"]["id"], "trip-021")

    def test_trips_without_energy_do_not_skew_consumption(self):
        now = datetime(2026, 11, 30, tzinfo=UTC)
        no_energy = raw_trip(22)
        no_energy["energyConsumptions"] = []
        store = {}
        trips.merge_trips(
            store, [trips.normalize_trip(raw_trip(20)), trips.normalize_trip(no_energy)]
        )
        summary = trips.summarize(store, now)
        # 33.8 km driven, but only the trip with energy counts for the average
        self.assertEqual(summary["distance_30d_km"], 33.8)
        self.assertEqual(summary["consumption_30d_kwh_100km"], 19.41)


class StatusPositionTests(unittest.TestCase):
    BODY: ClassVar[dict] = {
        "lastPosition": {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [4.7683, 52.3105, 12.0]},
            "properties": {"updatedAt": "2026-11-29T16:20:00Z", "heading": 90},
        }
    }

    def test_parses_geojson_lon_lat_order_and_ignores_altitude(self):
        pos = trips.parse_status_position(self.BODY)
        self.assertEqual((pos["latitude"], pos["longitude"]), (52.3105, 4.7683))
        self.assertEqual(pos["at"], "2026-11-29T16:20:00+00:00")
        self.assertEqual(pos["source"], "live")

    def test_missing_or_broken_is_none(self):
        for bad in (
            None,
            {},
            {"lastPosition": None},
            {"lastPosition": {}},
            {"lastPosition": {"geometry": {"coordinates": [4.89]}}},
            {"lastPosition": {"geometry": {"coordinates": ["a", "b"]}}},
            {"lastPosition": {"geometry": {"coordinates": [4.89, 95.0]}}},
            {"lastPosition": {"geometry": {"coordinates": [200.0, 51.0]}}},
        ):
            self.assertIsNone(trips.parse_status_position(bad), bad)

    def test_no_timestamp_is_still_a_position(self):
        body = {"lastPosition": {"geometry": {"coordinates": [4.8926, 52.3731]}}}
        self.assertIsNone(trips.parse_status_position(body)["at"])

    def test_summary_prefers_live_over_last_trip(self):
        store = {}
        t = trips.normalize_trip(raw_trip(1), store_locations=True)
        store[t["id"]] = t
        self.assertEqual(trips.summarize(store)["position"]["source"], "last_trip")
        live = trips.parse_status_position(self.BODY)
        self.assertEqual(trips.summarize(store, live=live)["position"]["source"], "live")


if __name__ == "__main__":
    unittest.main()


def _trip(n, start, stop, km, minute=0):
    """A stored trip on day n with given (lat, lon) start/stop."""
    t = trips.normalize_trip(raw_trip(n, distance=km), store_locations=True)
    t["start_lat"], t["start_lon"] = start
    if stop is None:
        t.pop("stop_lat", None)
        t.pop("stop_lon", None)
    else:
        t["stop_lat"], t["stop_lon"] = stop
    return t


HOME, WORK, MID = (52.3731, 4.8926), (52.0907, 5.1214), (52.3105, 4.7683)


class EndPointTests(unittest.TestCase):
    def test_next_trips_start_wins_over_copied_stop(self):
        # the real pattern: 32 km trip whose "stop" is just the start again
        ordered = [_trip(1, HOME, HOME, 32.5), _trip(2, WORK, WORK, 32.2)]
        self.assertEqual(trips.trip_end(ordered, 0), (*WORK, "next_start"))

    def test_next_start_also_fixes_a_halfway_stop(self):
        ordered = [_trip(1, HOME, MID, 32.5), _trip(2, WORK, WORK, 32.2)]
        self.assertEqual(trips.trip_end(ordered, 0)[2], "next_start")
        self.assertEqual(trips.trip_end(ordered, 0)[:2], WORK)

    def test_last_trip_with_copied_stop_has_no_end(self):
        ordered = [_trip(1, HOME, HOME, 32.5)]
        self.assertIsNone(trips.trip_end(ordered, 0))

    def test_last_trip_with_a_different_stop_is_reported(self):
        ordered = [_trip(1, HOME, WORK, 32.5)]
        self.assertEqual(trips.trip_end(ordered, 0), (*WORK, "reported"))

    def test_very_short_trip_may_end_where_it_started(self):
        ordered = [_trip(1, HOME, HOME, 0.1)]
        self.assertEqual(trips.trip_end(ordered, 0)[2], "reported")

    def test_no_stop_and_no_next_trip(self):
        self.assertIsNone(trips.trip_end([_trip(1, HOME, None, 5)], 0))

    def test_next_trip_without_start_falls_back_to_reported(self):
        nxt = _trip(2, HOME, None, 5)
        del nxt["start_lat"], nxt["start_lon"]
        self.assertEqual(trips.trip_end([_trip(1, HOME, WORK, 20), nxt], 0)[2], "reported")

    def test_annotate_ends_keeps_raw_data_and_adds_fields(self):
        ordered = [_trip(1, HOME, HOME, 32.5), _trip(2, WORK, WORK, 32.2)]
        out = trips.annotate_ends(ordered)
        self.assertEqual((out[0]["end_lat"], out[0]["end_source"]), (WORK[0], "next_start"))
        self.assertIsNone(out[1]["end_lat"])
        self.assertEqual(out[0]["stop_lat"], HOME[0])  # raw value untouched
        self.assertNotIn("end_lat", ordered[0])  # input not mutated

    def test_last_position_skips_untrustworthy_newest_trip(self):
        store = {t["id"]: t for t in [_trip(1, HOME, HOME, 32.5), _trip(2, WORK, WORK, 32.2)]}
        pos = trips.last_position(store)
        # newest trip's stop is a copy of its start -> use the end of the previous trip (= its start)
        self.assertEqual((pos["latitude"], pos["longitude"]), WORK)

    def test_distance_helper(self):
        self.assertAlmostEqual(trips.distance_m(*HOME, *HOME), 0, places=3)
        self.assertGreater(trips.distance_m(*HOME, *WORK), 20000)


class LiveEndTests(unittest.TestCase):
    LIVE: ClassVar[dict] = {"latitude": 52.0799, "longitude": 4.3113, "at": None, "source": "live"}

    def test_newest_finished_trip_ends_at_the_current_position(self):
        ordered = [_trip(1, HOME, HOME, 32.5), _trip(2, WORK, WORK, 32.2)]
        out = trips.annotate_ends(ordered, self.LIVE)
        self.assertEqual(
            (out[1]["end_lat"], out[1]["end_lon"], out[1]["end_source"]), (52.0799, 4.3113, "live")
        )
        self.assertEqual(out[0]["end_source"], "next_start")  # older trips unchanged

    def test_unfinished_trip_does_not_get_the_current_position(self):
        last = _trip(2, WORK, WORK, 32.2)
        last["done"] = False
        out = trips.annotate_ends([_trip(1, HOME, HOME, 5), last], self.LIVE)
        self.assertNotEqual(out[1]["end_source"], "live")

    def test_without_live_position_nothing_changes(self):
        ordered = [_trip(1, HOME, HOME, 32.5)]
        self.assertIsNone(trips.annotate_ends(ordered)[0]["end_lat"])

    def test_live_beats_a_reported_stop_that_may_be_a_halfway_snapshot(self):
        out = trips.annotate_ends([_trip(1, HOME, MID, 32.5)], self.LIVE)
        self.assertEqual(out[0]["end_source"], "live")
