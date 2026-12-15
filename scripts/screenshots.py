"""Pictures for the README, made from the demo page: no TV, no real names or addresses.

    python scripts/screenshots.py [--lang en]

Writes docs/images/*.png and docs/images/tour.gif. Needs Microsoft Edge (headless) and Pillow. The screen of the TV is a
drawing made here, not a capture of a real device.
"""

import argparse
import base64
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from telora.i18n import TEXTS  # noqa: E402

OUT = ROOT / "docs" / "images"
SIZE = (1280, 760)
EDGE = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]
FONT = Path(r"C:\Windows\Fonts\segoeui.ttf")
BOLD = Path(r"C:\Windows\Fonts\segoeuib.ttf")
# name: query of the demo page
PAGES = {
    "list": "",
    "tv": "&tab=1",
    "keep": "&tab=1&keep=1",
    "settings": "&settings=1",
}


def font(size: int, bold: bool = False):
    path = BOLD if bold else FONT
    return ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default()


def gradient(size, top, bottom) -> Image.Image:
    width, height = size
    picture = Image.new("RGB", size)
    draw = ImageDraw.Draw(picture)
    for y in range(height):
        mix = y / max(1, height - 1)
        draw.line([(0, y), (width, y)], fill=tuple(int(a + (b - a) * mix) for a, b in zip(top, bottom, strict=True)))
    return picture


def rounded(picture: Image.Image, radius: int) -> Image.Image:
    mask = Image.new("L", picture.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([(0, 0), picture.size], radius, fill=255)
    out = Image.new("RGBA", picture.size)
    out.paste(picture, mask=mask)
    return out


COLORS = [
    ((255, 122, 89), (155, 42, 110)),
    ((70, 160, 255), (40, 60, 170)),
    ((90, 210, 160), (20, 110, 110)),
    ((250, 200, 80), (200, 90, 40)),
    ((180, 120, 255), (80, 40, 160)),
    ((255, 110, 160), (120, 40, 120)),
]


def tv_screen() -> Image.Image:
    """A made-up home screen of a TV."""
    screen = gradient((1280, 720), (16, 20, 36), (8, 9, 16))
    draw = ImageDraw.Draw(screen)
    draw.text((64, 34), "Home", font=font(26, True), fill=(240, 240, 245))
    for x, label in ((170, "Movies"), (270, "Shows"), (365, "Apps"), (452, "Library")):
        draw.text((x, 38), label, font=font(20), fill=(170, 172, 185))
    draw.ellipse([(1176, 30), (1216, 70)], fill=(90, 120, 255))
    hero = rounded(gradient((1152, 300), (88, 56, 190), (230, 110, 90)), 22)
    screen.paste(hero, (64, 96), hero)
    draw.text((104, 250), "Weekend picks", font=font(46, True), fill="white")
    draw.text((106, 312), "New films and series, chosen for you", font=font(22), fill=(240, 230, 240))
    draw.text((64, 424), "Continue watching", font=font(22, True), fill=(235, 235, 240))
    for index in range(5):
        tile = rounded(gradient((214, 120), *COLORS[index]), 14)
        screen.paste(tile, (64 + index * 234, 462), tile)
    draw.text((64, 604), "Apps", font=font(22, True), fill=(235, 235, 240))
    for index in range(7):
        tile = rounded(gradient((150, 70), *COLORS[(index + 2) % len(COLORS)]), 12)
        screen.paste(tile, (64 + index * 166, 640), tile)
    return screen


def app_picture(name: str, colors) -> str:
    banner = gradient((320, 180), *colors)
    draw = ImageDraw.Draw(banner)
    text = font(44, True)
    width = draw.textlength(name, font=text)
    draw.text(((320 - width) / 2, 60), name, font=text, fill="white")
    return encode(banner, "PNG")


def encode(picture: Image.Image, kind: str) -> str:
    data = io.BytesIO()
    picture.save(data, kind, quality=88)
    return base64.b64encode(data.getvalue()).decode()


def page(folder: Path, lang: str) -> Path:
    demo = {
        "texts": TEXTS[lang],
        "picture": encode(tv_screen(), "JPEG"),
        "apps": [
            {"name": name, "component": "a/b", "picture": app_picture(name, COLORS[index])}
            for index, name in enumerate(["Music", "Films", "Photos", "Browser", "Games", "News"])
        ],
    }
    html = (ROOT / "telora" / "ui" / "index.html").read_text("utf-8")
    html = html.replace("<head>", "<head>\n<script>window.DEMO = " + json.dumps(demo) + ";</script>", 1)
    path = folder / "index.html"
    path.write_text(html, "utf-8")
    return path


def capture(edge: Path, url: str, target: Path) -> None:
    subprocess.run(
        [
            str(edge),
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--window-size={SIZE[0]},{SIZE[1]}",
            "--virtual-time-budget=4000",
            f"--screenshot={target}",
            url,
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", default="en", choices=sorted(TEXTS))
    args = parser.parse_args()
    edge = next((path for path in EDGE if path.exists()), None)
    if not edge:
        print("Microsoft Edge not found")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    frames = []
    with tempfile.TemporaryDirectory() as temp:
        source = page(Path(temp), args.lang)
        for name, query in PAGES.items():
            target = OUT / f"{name}.png"
            capture(edge, source.as_uri() + "?demo=1" + query, target)
            frames.append(Image.open(target).convert("RGB"))
            print("wrote", target.relative_to(ROOT))
    small = [frame.resize((960, 570), Image.LANCZOS) for frame in frames]
    small[0].save(OUT / "tour.gif", save_all=True, append_images=small[1:], duration=2200, loop=0, optimize=True)
    print("wrote", (OUT / "tour.gif").relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
