"""Test helpers: load the HA-free modules without importing Home Assistant."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
from pathlib import Path

PKG = "stellantis_trips"
ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "stellantis_trips"


def load(name: str):
    """Import ``stellantis_trips.<name>`` straight from its file."""
    if PKG not in sys.modules:
        pkg = types.ModuleType(PKG)
        pkg.__path__ = [str(ROOT)]  # lets relative imports resolve
        sys.modules[PKG] = pkg
    full = f"{PKG}.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


def raw_trip(n: int, **over):
    """A trip shaped like the real API answer (values are made up)."""
    base = {
        "id": f"trip-{n:03d}",
        "startedAt": f"2026-11-{n:02d}T09:25:08Z",
        "stoppedAt": f"2026-11-{n:02d}T09:43:08Z",
        "duration": 1080,
        "distance": 16.9,
        "createdAt": f"2026-11-{n:02d}T09:43:08Z",
        "updatedAt": f"2026-11-{n:02d}T09:43:10Z",
        "done": True,
        "startEnergies": [{"type": "Electric", "subType": "ElectricEnergy"}],
        "endEnergies": [{"type": "Electric", "subType": "ElectricEnergy"}],
        "energyConsumptions": [
            {"consumption": 3280.0, "avgConsumption": 19408.285, "type": "Electric"}
        ],
        "kinetic": {"avgSpeed": 56.33, "maxSpeed": 0.0},
        "startMileage": 8870.2,
        "startPosition": {"geometry": {"type": "Point", "coordinates": [4.8926, 52.3731]}},
        "stopPosition": {"geometry": {"type": "Point", "coordinates": [4.9003, 52.3791]}},
    }
    base.update(over)
    return base


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self._body = body

    async def json(self, content_type=None):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body

    async def __aenter__(self):
        await asyncio.sleep(0)  # like a real network call: lets other tasks run
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    """Plays back scripted answers: a list of (status, body) or a callable."""

    def __init__(self, script):
        self.script = script
        self.calls: list[tuple[str, str, dict]] = []

    def request(self, method, url, headers=None):
        self.calls.append((method, url, headers or {}))
        if callable(self.script):
            status, body = self.script(method, url, headers or {})
        else:
            status, body = self.script.pop(0)
        return FakeResponse(status, body)
