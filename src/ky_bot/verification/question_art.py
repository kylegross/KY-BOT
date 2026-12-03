"""Numbered intake questions with the shared silver KY BOT lettering."""

import io
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from ky_bot.checklists.artwork import title_image
from ky_bot.design.typography import font_file


@lru_cache(maxsize=256)
def question_image(index, question):
    number = Image.open(io.BytesIO(title_image(str(index), "silver_neon", layout="text")))
    number = number.crop(number.getbbox())
    font = ImageFont.truetype(str(font_file("body")), 36)
    words, lines, line = question.split(), [], ""
    for word in words:
        candidate = (line + " " + word).strip()
        if line and font.getlength(candidate) > 1450:
            lines.append(line)
            line = word
        else:
            line = candidate
    lines.append(line)
    image = Image.new("RGBA", (1600, max(70, len(lines) * 50 + 20)))
    image.alpha_composite(number, (12, 15))
    pen = ImageDraw.Draw(image)
    for row, text in enumerate(lines):
        pen.text((90, 6 + row * 50), text, font=font, fill="#D6E2F3")
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()
