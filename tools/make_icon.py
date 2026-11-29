"""Generate the integration icon (PNG + SVG) from one geometry definition.

Run: python tools/make_icon.py   (needs Pillow). Output goes to
custom_components/stellantis_trips/brand/ and docs/icon.svg.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "custom_components/stellantis_trips/brand"

# Everything is defined in a 256 x 256 design space.
TOP, BOTTOM = (38, 166, 154), (0, 105, 120)  # teal gradient
WHITE = (255, 255, 255)
RADIUS = 56
# Cubic bezier segments of the route: start -> end, an S-curve.
ROUTE = [
    ((70, 188), (70, 140), (186, 168), (186, 112)),
    ((186, 112), (186, 88), (150, 128), (128, 104)),
]
START = (70, 188)
END = (128, 104)  # pin tip
STROKE = 14
PIN_R = 30
PIN_H = 52  # head centre above the tip


def bezier(p0, p1, p2, p3, steps=300):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        pts.append(
            (
                u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
            )
        )
    return pts


def render(size: int) -> Image.Image:
    k = 4  # supersampling
    s = size * k / 256
    img = Image.new("RGBA", (size * k, size * k), (0, 0, 0, 0))
    grad = Image.new("RGBA", img.size)
    gp = grad.load()
    for y in range(img.size[1]):
        f = y / img.size[1]
        col = (*tuple(round(TOP[i] + (BOTTOM[i] - TOP[i]) * f) for i in range(3)), 255)
        for x in range(img.size[0]):
            gp[x, y] = col
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, img.size[0] - 1, img.size[1] - 1], RADIUS * s, fill=255
    )
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    pts: list[tuple[float, float]] = []
    for seg in ROUTE:
        pts += bezier(*seg)
    pts = [(x * s, y * s) for x, y in pts]
    r = STROKE * s / 2
    for x, y in pts:  # stamped discs give a perfectly smooth stroke
        d.ellipse([x - r, y - r, x + r, y + r], fill=WHITE)
    # start: ring, end: map pin whose tip is the route's end
    sx, sy = START[0] * s, START[1] * s
    d.ellipse([sx - 20 * s, sy - 20 * s, sx + 20 * s, sy + 20 * s], fill=WHITE)
    d.ellipse([sx - 9 * s, sy - 9 * s, sx + 9 * s, sy + 9 * s], fill=(*BOTTOM, 255))
    ex, ey = END[0] * s, END[1] * s
    hr, hy = PIN_R * s, (END[1] - PIN_H) * s
    d.polygon(
        [(ex - hr * 0.8, hy + hr * 0.6), (ex + hr * 0.8, hy + hr * 0.6), (ex, ey)], fill=WHITE
    )
    d.ellipse([ex - hr, hy - hr, ex + hr, hy + hr], fill=WHITE)
    d.ellipse([ex - 10 * s, hy - 10 * s, ex + 10 * s, hy + 10 * s], fill=(*BOTTOM, 255))
    return img.resize((size, size), Image.LANCZOS)


def svg() -> str:
    path = f"M{ROUTE[0][0][0]} {ROUTE[0][0][1]} " + " ".join(
        f"C{a[0]} {a[1]} {b[0]} {b[1]} {c[0]} {c[1]}" for _, a, b, c in ROUTE
    )
    ex, ey, hr, hy = END[0], END[1], PIN_R, END[1] - PIN_H
    pin = (
        f'<polygon points="{ex - hr * 0.8},{hy + hr * 0.6} {ex + hr * 0.8},{hy + hr * 0.6} {ex},{ey}" fill="#fff"/>'
        f'<circle cx="{ex}" cy="{hy}" r="{hr}" fill="#fff"/>'
        f'<circle cx="{ex}" cy="{hy}" r="10" fill="rgb{BOTTOM}"/>'
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">'
        f'<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="rgb{TOP}"/>'
        f'<stop offset="1" stop-color="rgb{BOTTOM}"/></linearGradient></defs>'
        f'<rect width="256" height="256" rx="{RADIUS}" fill="url(#g)"/>'
        f'<path d="{path}" fill="none" stroke="#fff" stroke-width="{STROKE}" stroke-linecap="round"/>'
        f'<circle cx="{START[0]}" cy="{START[1]}" r="20" fill="#fff"/>'
        f'<circle cx="{START[0]}" cy="{START[1]}" r="9" fill="rgb{BOTTOM}"/>{pin}</svg>\n'
    )


if __name__ == "__main__":
    BRAND.mkdir(parents=True, exist_ok=True)
    render(256).save(BRAND / "icon.png")
    render(512).save(BRAND / "icon@2x.png")
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs/icon.svg").write_text(svg())
