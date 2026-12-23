"""The icon, drawn in code so it can change colour. deploy/windows/build.sh uses it for the .ico file too."""

from __future__ import annotations

from PIL import Image, ImageDraw


def picture(ring: str, size: int = 64) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw, unit = ImageDraw.Draw(image), size / 64
    draw.ellipse([2 * unit, 2 * unit, 62 * unit, 62 * unit], fill="#0e0e0e", outline=ring, width=round(8 * unit))
    draw.ellipse([24 * unit, 24 * unit, 40 * unit, 40 * unit], fill=ring)
    return image
