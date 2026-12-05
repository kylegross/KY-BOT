"""Build Menu Appearance dashboard artwork with the existing KY BOT lettering."""

import io
from pathlib import Path

from PIL import Image

from ky_bot.checklists.artwork import title_image
from ky_bot.design.menu_introductions import introduction_band
from ky_bot.design.typography import font_file

root = Path(__file__).resolve().parents[1] / "src/ky_bot/dashboard/static/art"
image = Image.open(io.BytesIO(title_image("MENU APPEARANCE", "silver_neon", layout="text")))
image.crop(image.getbbox()).save(root / "settings-menu-appearance.png")
for width, suffix in ((1600, ""), (736, "-mobile")):
    introduction_band(
        "menu_appearance", width, str(font_file("body")), font_size=round(width * 44 / 1600)
    ).save(root / f"intro-menu-appearance{suffix}.png")
