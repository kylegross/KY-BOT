"""Generate dashboard lettering without distributing licensed font binaries."""

import io
from pathlib import Path

from PIL import Image

from ky_bot.checklists.artwork import title_image
from ky_bot.design.menu_introductions import INTRODUCTIONS, introduction_band
from ky_bot.design.typography import font_file

root = Path(__file__).resolve().parents[1] / "src/ky_bot/dashboard/static/art"
for name, text in {
    "settings-welcome-setup": "WELCOME SETUP",
    "settings-welcome-active": "ACTIVE VERIFICATIONS",
    **{f"welcome-number-{index}": str(index) for index in range(1, 6)},
}.items():
    image = Image.open(io.BytesIO(title_image(text, "silver_neon", layout="text")))
    image.crop(image.getbbox()).save(root / (name + ".png"), "PNG")
for width, suffix in ((1600, ""), (736, "-mobile")):
    image = introduction_band(
        "verification",
        width,
        str(font_file("body")),
        font_size=round(width * 44 / 1600),
        text=INTRODUCTIONS["verification"],
    )
    image.save(root / ("intro-verification" + suffix + ".png"), "PNG")
print("Built welcome dashboard titles, silver numbers and descriptions.")
