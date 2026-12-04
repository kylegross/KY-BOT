"""Readable rules with metallic KY BOT list markers and aligned wrapped text."""

import io
from pathlib import Path

from PIL import Image

from ky_bot.design.footers import text_ink
from ky_bot.design.metallic import using_palette
from ky_bot.design.typography import text_mask
from ky_bot.design.unicode_text import text_image, wrap_text

# Only list markers use VONCA. Rule wording uses the bundled ordinary sans-serif face.
BODY_FONT = str(Path(__file__).resolve().parents[1] / "design/assets/fonts/NotoSans-Regular.ttf")


def rules_images(
    rules, style, marker, *, finish="silver_neon", palette=None, color=None, body_color="#D6E2F3"
):
    """Group images so every rule retains its full accessible text within Discord's limits."""
    markers = {"bullets": "•", "arrows": "→", "dashes": "—", "custom": marker}
    entries = [
        (f"{index}." if style == "numbered" else markers.get(style, ""), rule)
        for index, rule in enumerate(rules, 1)
    ]
    if sum(len(mark) + len(rule) + 2 for mark, rule in entries) > 4000:
        raise ValueError("Shorten the rules after expanding server-name placeholders.")
    groups, group, length = [], [], 0
    for mark, rule in entries:
        size = len(mark) + len(rule) + 2
        if group and length + size > 960:
            groups.append(group)
            group, length = [], 0
        group.append((mark, rule))
        length += size
    if group:
        groups.append(group)
    result = []
    for group in groups:
        labels = []
        with using_palette(palette):
            for mark, _ in group:
                if not mark:
                    labels.append(None)
                    continue
                mask = text_mask(mark, role="display", size=42, min_size=42, max_width=4000)
                if mask.width > 240:
                    mask = mask.resize(
                        (240, max(1, round(mask.height * 240 / mask.width))),
                        Image.Resampling.LANCZOS,
                    )
                labels.append(text_ink(mask, finish, color))
        indent = max((label.width for label in labels if label is not None), default=0)
        left = 14 + indent + (22 if indent else 0)
        rows, y = [], 12
        for (mark, rule), label in zip(group, labels):
            lines = wrap_text(rule, 36, BODY_FONT, 1580 - left, max_lines=200)
            rows.append((label, lines, y))
            y += max(52, len(lines) * 52) + 18
        image = Image.new("RGBA", (1600, y + 2))
        for label, lines, top in rows:
            if label is not None:
                image.alpha_composite(label, (14 + indent - label.width, top + 3))
            for index, line in enumerate(lines):
                ink = text_image(line, 36, BODY_FONT, body_color)
                image.alpha_composite(ink, (left, top + index * 52))
        stream = io.BytesIO()
        image.save(stream, "PNG")
        description = "\n".join((mark + " " + rule).strip() for mark, rule in group)
        if len(description) > 1024:
            description = "\n".join(rule for _, rule in group)
        result.append((stream.getvalue(), description))
    return result
