"""Lucide icon loader for the Pillow cards.

SVG files live in ``assets/icons`` and are rendered on demand with CairoSVG,
then cached per name, size, and colour. Icons are ISC licensed, see
``assets/icons/LICENSE``.
"""

from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

import cairosvg
from PIL import Image

ICON_DIR = Path(__file__).with_name("assets") / "icons"


def available() -> set[str]:
    """Names of all bundled icon files."""
    return {path.stem for path in ICON_DIR.glob("*.svg")}


@lru_cache(maxsize=128)
def icon(name: str, size: int, color: tuple[int, int, int]) -> Image.Image:
    """Return a cached RGBA icon tinted with ``color`` at ``size`` pixels."""
    source = ICON_DIR / f"{name}.svg"
    if not source.exists():
        raise FileNotFoundError(f"icon not found: {name}")
    hex_color = "#%02x%02x%02x" % color
    svg = source.read_text(encoding="utf-8").replace("currentColor", hex_color)
    png = cairosvg.svg2png(bytestring=svg.encode("utf-8"), output_width=size, output_height=size)
    return Image.open(io.BytesIO(png)).convert("RGBA")
