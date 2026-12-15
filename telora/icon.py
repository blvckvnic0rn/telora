"""Draws the app icon. ``python -m telora.icon telora/assets/icon.ico`` regenerates the file."""

import sys

from PIL import Image, ImageDraw


def draw(size: int = 256) -> Image.Image:
    s = 1024
    image = Image.new("RGBA", (s, s))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((32, 32, 992, 992), 220, fill="#14161f")
    d.rounded_rectangle((170, 240, 854, 690), 70, outline="#7c9cff", width=56)
    d.polygon([(440, 350), (440, 580), (640, 465)], fill="#ffffff")
    d.rounded_rectangle((370, 770, 654, 826), 28, fill="#7c9cff")
    return image.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    draw().save(sys.argv[1], sizes=[(n, n) for n in (16, 20, 24, 32, 48, 64, 128, 256)])
