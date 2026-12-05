"""Build the checklist dashboard heading and centered brand description."""

import io
from pathlib import Path

from PIL import Image

from ky_bot.checklists.artwork import title_image
from ky_bot.design.menu_introductions import introduction_band
from ky_bot.design.typography import font_file

root = Path(__file__).resolve().parents[1] / "src/ky_bot/dashboard/static/art"
image = Image.open(io.BytesIO(title_image("CHECKLIST SETUP", "silver_neon", layout="text")))
image.crop(image.getbbox()).save(root / "settings-checklists.png")
for width, suffix in ((1600, ""), (736, "-mobile")):
    image = introduction_band(
        "checklist_setup", width, str(font_file("body")), font_size=round(width * 44 / 1600)
    )
    image.save(root / ("intro-checklist-setup" + suffix + ".png"))
