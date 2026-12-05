"""Build the automation dashboard headings using the shared KY BOT lettering."""

import io
from pathlib import Path

from PIL import Image

from ky_bot.checklists.artwork import title_image

root = Path(__file__).resolve().parents[1] / "src/ky_bot/dashboard/static/art"
for feature in ("autodelete", "autothread"):
    image = Image.open(io.BytesIO(title_image(feature.upper(), "silver_neon", layout="text")))
    image.crop(image.getbbox()).save(root / f"settings-{feature}.png")

strips = root.parents[2] / "design/assets/strips"
for style in ("dark_silver", "gold", "silver_neon", "red_iridescent"):
    (strips / f"{style}_ky_strip_thread_starter_message.png").write_bytes(
        title_image("THREAD STARTER MESSAGE", style)
    )
