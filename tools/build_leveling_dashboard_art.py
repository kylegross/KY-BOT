"""Build the dashboard heading using the existing KY BOT lettering."""

import io
from pathlib import Path

from PIL import Image

from ky_bot.checklists.artwork import title_image
from ky_bot.design.menu_introductions import introduction_band
from ky_bot.design.typography import font_file

root = Path(__file__).resolve().parents[1] / "src/ky_bot/dashboard/static/art"
image = Image.open(io.BytesIO(title_image("LEVELING", "silver_neon", layout="text")))
image.crop(image.getbbox()).save(root / "settings-leveling.png")
for width, suffix in ((1600, ""), (736, "-mobile")):
    introduction_band(
        "leveling", width, str(font_file("body")), font_size=44
    ).save(root / f"intro-leveling{suffix}.png")
