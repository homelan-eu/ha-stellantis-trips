"""Loading the per-brand OAuth configuration (blocking, run in an executor)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_brands() -> dict[str, Any]:
    """Return the parsed ``brands.json``."""
    return json.loads(Path(__file__).with_name("brands.json").read_text(encoding="utf-8"))


def brand_label(brand: str) -> str:
    """``MyOpel`` -> ``Opel``."""
    return brand[2:] if brand.startswith("My") else brand
