"""Minimal Stellantis (PSA) connected-car API client for trip history.

This module deliberately does not import Home Assistant so it can be tested
standalone. It only needs an object with an aiohttp-style
``request(method, url, headers=...)`` async context manager.

Credits: the OAuth endpoints and the per-brand/per-country application
credentials (``brands.json``) come from the MIT-licensed
https://github.com/andreadegiovine/homeassistant-stellantis-vehicles
"""

from __future__ import annotations

import asyncio
import base64
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

from .const import HISTORY_START, MAX_PAGES, TRIPS_URL, VEHICLES_URL
from .trips import parse_status_position

REFRESH_MARGIN = timedelta(minutes=5)
_CODE_RE = re.compile(r"^[A-Za-z0-9._~-]{8,}$")


class StellantisError(Exception):
    """Base error."""


class AuthError(StellantisError):
    """The account must log in again (refresh token rejected)."""


class RateLimitError(StellantisError):
    """Too many requests."""


class ApiError(StellantisError):
    """Any other API or connection failure."""


@dataclass
class Tokens:
    """OAuth tokens."""

    access_token: str
    refresh_token: str
    expires_at: datetime

    def to_dict(self) -> dict[str, str]:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Tokens:
        return cls(
            access_token=data["access_token"],
            refresh_token=data["refresh_token"],
            expires_at=datetime.fromisoformat(data["expires_at"]),
        )


@dataclass(frozen=True)
class BrandConfig:
    """Everything needed to talk to one brand in one country."""

    brand: str
    country: str
    oauth_url: str
    realm: str
    scheme: str
    locale: str
    client_id: str
    client_secret: str

    @property
    def redirect_uri(self) -> str:
        return f"{self.scheme}://oauth2redirect/{self.country.lower()}"

    @property
    def authorize_url(self) -> str:
        return (
            f"{self.oauth_url}/am/oauth2/authorize"
            f"?client_id={self.client_id}&response_type=code"
            f"&redirect_uri={self.redirect_uri}"
            f"&scope=openid%20profile%20email&locale={self.locale}"
        )

    @property
    def token_url(self) -> str:
        return f"{self.oauth_url}/am/oauth2/access_token"

    @property
    def basic_auth(self) -> str:
        raw = f"{self.client_id}:{self.client_secret}".encode()
        return "Basic " + base64.b64encode(raw).decode()


def build_brand_config(brands: dict[str, Any], brand: str, country: str) -> BrandConfig:
    """Return the config for a brand/country from the parsed brands.json."""
    brand_data = brands[brand]
    country_data = brand_data["configs"][country]
    return BrandConfig(
        brand=brand,
        country=country,
        oauth_url=brand_data["oauth_url"],
        realm=brand_data["realm"],
        scheme=brand_data["scheme"],
        locale=country_data["locale"],
        client_id=country_data["client_id"],
        client_secret=country_data["client_secret"],
    )


def extract_oauth_code(text: str) -> str | None:
    """Pull the OAuth code out of whatever the user pasted.

    Accepts the full ``mymopsdk://...?code=...&scope=...`` link, a query string
    or the bare code.
    """
    text = (text or "").strip().strip("`'\"")
    if not text:
        return None
    if "code=" in text:
        query = urlparse(text).query or text.split("?", 1)[-1]
        values = parse_qs(query).get("code")
        text = values[0] if values else ""
    text = text.strip()
    return text if _CODE_RE.match(text) else None


def _query(params: dict[str, str]) -> str:
    return "&".join(f"{k}={quote(str(v), safe='/:-')}" for k, v in params.items())


def _utcnow() -> datetime:
    return datetime.now(UTC)


class StellantisClient:
    """Talks to the OAuth server and the connected-car API."""

    def __init__(
        self,
        session: Any,
        config: BrandConfig,
        tokens: Tokens | None = None,
        on_tokens: Callable[[Tokens], Awaitable[None] | None] | None = None,
        now: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._session = session
        self.config = config
        self.tokens = tokens
        self._on_tokens = on_tokens
        self._now = now
        self._lock = asyncio.Lock()

    # -- OAuth -----------------------------------------------------------

    async def _token_request(self, params: dict[str, str]) -> Tokens:
        url = f"{self.config.token_url}?{_query(params)}"
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": self.config.basic_auth,
        }
        status, body = await self._send("POST", url, headers)
        if status in (400, 401) or (isinstance(body, dict) and body.get("error")):
            error = body.get("error") if isinstance(body, dict) else None
            if error in (None, "invalid_grant", "invalid_request", "invalid_client"):
                raise AuthError(f"token request rejected ({status}, {error})")
            raise ApiError(f"token request failed ({status}, {error})")
        if status >= 400 or not isinstance(body, dict) or "access_token" not in body:
            raise ApiError(f"token request failed ({status})")
        return Tokens(
            access_token=body["access_token"],
            refresh_token=body["refresh_token"],
            expires_at=self._now() + timedelta(seconds=int(body.get("expires_in", 3600))),
        )

    async def async_exchange_code(self, code: str) -> Tokens:
        """Exchange a one-time authorization code for tokens."""
        self.tokens = await self._token_request(
            {
                "redirect_uri": self.config.redirect_uri,
                "grant_type": "authorization_code",
                "code": code,
            }
        )
        return self.tokens

    async def _async_refresh(self, stale: str | None) -> None:
        async with self._lock:
            if self.tokens is None:
                raise AuthError("no tokens")
            if stale is not None and self.tokens.access_token != stale:
                return  # somebody else already refreshed
            self.tokens = await self._token_request(
                {"grant_type": "refresh_token", "refresh_token": self.tokens.refresh_token}
            )
            if self._on_tokens is not None:
                result = self._on_tokens(self.tokens)
                if asyncio.iscoroutine(result):
                    await result

    # -- HTTP --------------------------------------------------------------

    async def _send(self, method: str, url: str, headers: dict[str, str]) -> tuple[int, Any]:
        try:
            async with self._session.request(method, url, headers=headers) as resp:
                try:
                    body = await resp.json(content_type=None)
                except Exception:
                    body = None
                return resp.status, body
        except (TimeoutError, OSError) as err:
            raise ApiError(f"connection problem: {err}") from err
        except Exception as err:
            raise ApiError(f"request failed: {err}") from err

    async def _get(self, url: str) -> Any:
        if self.tokens is None:
            raise AuthError("not logged in")
        if self.tokens.expires_at - self._now() < REFRESH_MARGIN:
            await self._async_refresh(self.tokens.access_token)
        for attempt in (1, 2):
            headers = {
                "Authorization": f"Bearer {self.tokens.access_token}",
                "x-introspect-realm": self.config.realm,
            }
            status, body = await self._send("GET", url, headers)
            if status == 401 and attempt == 1:
                await self._async_refresh(self.tokens.access_token)
                continue
            if status == 401:
                raise AuthError("API rejected the access token")
            if status == 429:
                raise RateLimitError("rate limited")
            if status >= 400:
                raise ApiError(f"API error {status}")
            return body
        raise ApiError("unreachable")  # pragma: no cover

    def _common(self) -> dict[str, str]:
        return {"client_id": self.config.client_id, "locale": self.config.locale}

    # -- API ---------------------------------------------------------------

    async def async_get_vehicles(self) -> list[dict[str, Any]]:
        """Return the vehicles of the account."""
        body = await self._get(f"{VEHICLES_URL}?{_query(self._common())}")
        vehicles = ((body or {}).get("_embedded") or {}).get("vehicles") or []
        return [v for v in vehicles if v.get("id")]

    async def async_get_position(self, vehicle_id: str) -> dict[str, Any] | None:
        """Current position of the vehicle (one extra API call), or None."""
        url = f"{VEHICLES_URL}/{vehicle_id}/status?{_query(self._common())}"
        return parse_status_position(await self._get(url))

    async def async_get_trips(
        self, vehicle_id: str, since: datetime | str | None = None
    ) -> list[dict[str, Any]]:
        """Return all raw trips since ``since`` (every page)."""
        if since is None:
            since = HISTORY_START
        if isinstance(since, datetime):
            since = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
        params = {**self._common(), "timestamps": f"{since}/", "distance": "0.1-"}
        base = f"{TRIPS_URL.format(vehicle_id=vehicle_id)}?{_query(params)}"
        trips: list[dict[str, Any]] = []
        url: str | None = base
        seen: set[str] = set()
        for _ in range(MAX_PAGES):
            if url is None or url in seen:
                break
            seen.add(url)
            body = await self._get(url) or {}
            trips.extend((body.get("_embedded") or {}).get("trips") or [])
            url = self._next_page(base, body)
        return trips

    @staticmethod
    def _next_page(base: str, body: dict[str, Any]) -> str | None:
        links = body.get("_links") or {}
        for rel in ("next",):
            href = (links.get(rel) or {}).get("href")
            if href:
                return _with_page_token(base, href)
        last = (links.get("last") or {}).get("href")
        current = (links.get("self") or {}).get("href")
        if last and last != current:
            return _with_page_token(base, last)
        return None


def _with_page_token(base: str, href: str) -> str | None:
    """Return ``base`` with the pageToken of ``href`` (the server's own link)."""
    token = parse_qs(urlparse(href).query).get("pageToken")
    if not token:
        return None
    return f"{base}&pageToken={quote(token[0], safe='')}"
