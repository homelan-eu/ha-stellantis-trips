"""Tests for the API client with a scripted fake HTTP session."""

from __future__ import annotations

import asyncio
import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from support import FakeSession, load, raw_trip

api = load("api")
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
BRANDS = json.loads(
    (
        Path(__file__).resolve().parents[1] / "custom_components/stellantis_trips/brands.json"
    ).read_text()
)


def config():
    return api.build_brand_config(BRANDS, "MyOpel", "NL")


def tokens(minutes_left=600, access="ACCESS-1", refresh="REFRESH-1"):
    return api.Tokens(access, refresh, NOW + timedelta(minutes=minutes_left))


def token_answer(access="ACCESS-2", refresh="REFRESH-2"):
    return (200, {"access_token": access, "refresh_token": refresh, "expires_in": 43199})


def make(script, tok=None, saved=None):
    async def on_tokens(t):
        if saved is not None:
            saved.append(t)

    session = FakeSession(script)
    client = api.StellantisClient(session, config(), tok, on_tokens=on_tokens, now=lambda: NOW)
    return client, session


def run(coro):
    return asyncio.run(coro)


class CodeExtractionTests(unittest.TestCase):
    def test_full_link(self):
        link = "mymopsdk://oauth2redirect/nl?code=11111111-2222-3333-4444-555555555555&scope=openid%20profile%20email&state="
        self.assertEqual(api.extract_oauth_code(link), "11111111-2222-3333-4444-555555555555")

    def test_bare_code_and_whitespace(self):
        self.assertEqual(api.extract_oauth_code("  abcdef12-3456  \n"), "abcdef12-3456")

    def test_query_only(self):
        self.assertEqual(api.extract_oauth_code("code=abcdef12-3456&scope=x"), "abcdef12-3456")

    def test_garbage_and_empty(self):
        for bad in ("", None, "   ", "code=", "mymopsdk://oauth2redirect/nl", "a b c", "x"):
            self.assertIsNone(api.extract_oauth_code(bad), bad)


class BrandConfigTests(unittest.TestCase):
    def test_opel_nl(self):
        cfg = config()
        self.assertEqual(cfg.redirect_uri, "mymopsdk://oauth2redirect/nl")
        self.assertIn("idpcvs.opel.com/am/oauth2/authorize?client_id=", cfg.authorize_url)
        self.assertIn("redirect_uri=mymopsdk://oauth2redirect/nl", cfg.authorize_url)
        self.assertTrue(cfg.basic_auth.startswith("Basic "))

    def test_every_brand_country_builds(self):
        for brand, data in BRANDS.items():
            for country in data["configs"]:
                cfg = api.build_brand_config(BRANDS, brand, country)
                self.assertTrue(cfg.client_id and cfg.client_secret and cfg.locale)


class OAuthTests(unittest.TestCase):
    def test_exchange_code(self):
        client, session = make([token_answer("A", "R")])
        result = run(client.async_exchange_code("the-code-1234"))
        self.assertEqual((result.access_token, result.refresh_token), ("A", "R"))
        self.assertEqual(result.expires_at, NOW + timedelta(seconds=43199))
        method, url, headers = session.calls[0]
        query = parse_qs(urlparse(url).query)
        self.assertEqual(method, "POST")
        self.assertEqual(query["grant_type"], ["authorization_code"])
        self.assertEqual(query["code"], ["the-code-1234"])
        self.assertEqual(query["redirect_uri"], ["mymopsdk://oauth2redirect/nl"])
        self.assertTrue(headers["Authorization"].startswith("Basic "))

    def test_used_code_is_an_auth_error(self):
        client, _ = make([(400, {"error": "invalid_grant", "error_description": "invalid"})])
        with self.assertRaises(api.AuthError):
            run(client.async_exchange_code("old-code-1234"))

    def test_server_down_is_api_error_not_auth_error(self):
        client, _ = make([(503, None)])
        with self.assertRaises(api.ApiError):
            run(client.async_exchange_code("code-12345"))


class RequestTests(unittest.TestCase):
    def test_refreshes_before_expiry_and_saves_rotated_token(self):
        saved = []
        script = [
            token_answer("ACCESS-2", "REFRESH-2"),
            (200, {"_embedded": {"vehicles": [{"id": "veh-1", "vin": "V"}]}}),
        ]
        client, session = make(script, tokens(minutes_left=2), saved)
        vehicles = run(client.async_get_vehicles())
        self.assertEqual(vehicles[0]["id"], "veh-1")
        # first call was the refresh, using the OLD refresh token
        refresh_query = parse_qs(urlparse(session.calls[0][1]).query)
        self.assertEqual(refresh_query["grant_type"], ["refresh_token"])
        self.assertEqual(refresh_query["refresh_token"], ["REFRESH-1"])
        # the data call used the NEW access token, and the rotation was persisted
        self.assertEqual(session.calls[1][2]["Authorization"], "Bearer ACCESS-2")
        self.assertEqual(saved[-1].refresh_token, "REFRESH-2")

    def test_no_refresh_when_token_is_fresh(self):
        client, session = make([(200, {"_embedded": {"vehicles": []}})], tokens(600))
        run(client.async_get_vehicles())
        self.assertEqual(len(session.calls), 1)

    def test_401_triggers_one_refresh_then_retry(self):
        script = [(401, None), token_answer("ACCESS-2", "REFRESH-2"), (200, {"_embedded": {}})]
        client, session = make(script, tokens(600))
        self.assertEqual(run(client.async_get_vehicles()), [])
        self.assertEqual(len(session.calls), 3)
        self.assertEqual(session.calls[2][2]["Authorization"], "Bearer ACCESS-2")

    def test_persistent_401_is_auth_error(self):
        script = [(401, None), token_answer(), (401, None)]
        client, _ = make(script, tokens(600))
        with self.assertRaises(api.AuthError):
            run(client.async_get_vehicles())

    def test_rejected_refresh_token_is_auth_error(self):
        client, _ = make([(400, {"error": "invalid_grant"})], tokens(1))
        with self.assertRaises(api.AuthError):
            run(client.async_get_vehicles())

    def test_rate_limit(self):
        client, _ = make([(429, None)], tokens(600))
        with self.assertRaises(api.RateLimitError):
            run(client.async_get_vehicles())

    def test_server_error_and_connection_error(self):
        client, _ = make([(500, None)], tokens(600))
        with self.assertRaises(api.ApiError):
            run(client.async_get_vehicles())

        def boom(*a):
            raise OSError("no route")

        client, _ = make(boom, tokens(600))
        with self.assertRaises(api.ApiError):
            run(client.async_get_vehicles())

    def test_not_logged_in(self):
        client, _ = make([], None)
        with self.assertRaises(api.AuthError):
            run(client.async_get_vehicles())

    def test_concurrent_calls_refresh_only_once(self):
        calls = {"refresh": 0}

        def script(method, url, headers):
            if "access_token" in url:
                calls["refresh"] += 1
                return token_answer("ACCESS-2", "REFRESH-2")
            return 200, {"_embedded": {"vehicles": []}}

        client, _ = make(script, tokens(minutes_left=1))

        async def both():
            await asyncio.gather(client.async_get_vehicles(), client.async_get_vehicles())

        run(both())
        self.assertEqual(calls["refresh"], 1)


class TripsTests(unittest.TestCase):
    def test_single_page(self):
        body = {
            "_links": {
                "self": {"href": "https://x/trips?pageToken=A"},
                "last": {"href": "https://x/trips?pageToken=A"},
            },
            "_embedded": {"trips": [raw_trip(1), raw_trip(2)]},
        }
        client, session = make([(200, body)], tokens(600))
        result = run(client.async_get_trips("veh-1", since=datetime(2026, 11, 1, tzinfo=UTC)))
        self.assertEqual(len(result), 2)
        url = session.calls[0][1]
        self.assertIn("/vehicles/veh-1/trips?", url)
        self.assertIn("timestamps=2026-11-01T00:00:00/", url)  # slash and colons kept readable
        self.assertIn("distance=0.1-", url)
        self.assertEqual(len(session.calls), 1)

    def test_follows_next_links(self):
        page1 = {
            "_links": {"self": {"href": "u?pageToken=P1"}, "next": {"href": "u?pageToken=P2"}},
            "_embedded": {"trips": [raw_trip(1)]},
        }
        page2 = {
            "_links": {"self": {"href": "u?pageToken=P2"}, "next": {"href": "u?pageToken=P3"}},
            "_embedded": {"trips": [raw_trip(2)]},
        }
        page3 = {
            "_links": {"self": {"href": "u?pageToken=P3"}},
            "_embedded": {"trips": [raw_trip(3)]},
        }
        client, session = make([(200, page1), (200, page2), (200, page3)], tokens(600))
        result = run(client.async_get_trips("veh-1"))
        self.assertEqual([t["id"] for t in result], ["trip-001", "trip-002", "trip-003"])
        self.assertIn("pageToken=P2", session.calls[1][1])
        self.assertIn("pageToken=P3", session.calls[2][1])
        # the page token is added to the original query, not stacked
        self.assertEqual(session.calls[2][1].count("pageToken="), 1)

    def test_follows_last_when_no_next(self):
        page1 = {
            "_links": {"self": {"href": "u?pageToken=P1"}, "last": {"href": "u?pageToken=P2"}},
            "_embedded": {"trips": [raw_trip(1)]},
        }
        page2 = {
            "_links": {"self": {"href": "u?pageToken=P2"}, "last": {"href": "u?pageToken=P2"}},
            "_embedded": {"trips": [raw_trip(2)]},
        }
        client, session = make([(200, page1), (200, page2)], tokens(600))
        self.assertEqual(len(run(client.async_get_trips("veh-1"))), 2)
        self.assertEqual(len(session.calls), 2)

    def test_pagination_loop_is_guarded(self):
        page = {
            "_links": {"self": {"href": "u?pageToken=P1"}, "next": {"href": "u?pageToken=P1"}},
            "_embedded": {"trips": [raw_trip(1)]},
        }
        client, session = make(lambda *a: (200, page), tokens(600))
        run(client.async_get_trips("veh-1"))
        self.assertLessEqual(len(session.calls), 3)  # stops instead of looping forever

    def test_empty_answer(self):
        client, _ = make([(200, None)], tokens(600))
        self.assertEqual(run(client.async_get_trips("veh-1")), [])


class PositionTests(unittest.TestCase):
    def test_status_call_and_parse(self):
        body = {"lastPosition": {"geometry": {"coordinates": [4.7683, 52.3105]}, "properties": {}}}
        client, session = make([(200, body)], tokens(600))
        pos = run(client.async_get_position("veh-1"))
        self.assertEqual((pos["latitude"], pos["longitude"]), (52.3105, 4.7683))
        self.assertIn("/vehicles/veh-1/status?", session.calls[0][1])

    def test_no_position_in_answer(self):
        client, _ = make([(200, {"battery": {}})], tokens(600))
        self.assertIsNone(run(client.async_get_position("veh-1")))

    def test_errors_propagate_as_api_errors(self):
        client, _ = make([(503, None)], tokens(600))
        with self.assertRaises(api.ApiError):
            run(client.async_get_position("veh-1"))


if __name__ == "__main__":
    unittest.main()
