"""Readable rules with metallic KY BOT list markers and aligned wrapped text."""

import io
import re
from pathlib import Path

from PIL import Image

from ky_bot.design.footers import text_ink
from ky_bot.design.metallic import using_palette
from ky_bot.design.typography import text_mask
from ky_bot.design.unicode_text import text_image, wrap_text

# Only list markers use VONCA. Rule wording uses the bundled ordinary sans-serif face.
BODY_FONT = str(Path(__file__).resolve().parents[1] / "design/assets/fonts/NotoSans-Regular.ttf")


def rules_images(
    rules,
    style,
    marker,
    *,
    finish="silver_neon",
    palette=None,
    color=None,
    body_color="#D6E2F3",
    headings=False,
    labels=None,
):
    """Keep one continuous list so number widths and attachment gaps cannot shift its rows."""
    markers = {"bullets": "•", "arrows": "→", "dashes": "—", "custom": marker}
    entries = [
        (
            labels[index - 1]
            if labels
            else f"{index}."
            if style == "numbered"
            else markers.get(style, ""),
            rule,
        )
        for index, rule in enumerate(rules, 1)
    ]
    if sum(len(mark) + len(rule) + 2 for mark, rule in entries) > 4000:
        raise ValueError("Shorten the rules after expanding server-name placeholders.")
    groups = [entries] if entries else []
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
            if headings:
                title, _, explanation = rule.partition("\n")
                lines = [
                    (line, True)
                    for line in wrap_text(title, 36, BODY_FONT, 1580 - left, max_lines=200)
                ]
                lines += [
                    (line, False)
                    for line in wrap_text(explanation, 36, BODY_FONT, 1580 - left, max_lines=200)
                ]
            else:
                lines = [
                    (line, False)
                    for line in wrap_text(rule, 36, BODY_FONT, 1580 - left, max_lines=200)
                ]
            rows.append((label, lines, y))
            y += max(52, len(lines) * 52) + 18
        image = Image.new("RGBA", (1600, y + 2))
        for label, lines, top in rows:
            if label is not None:
                image.alpha_composite(label, (14 + indent - label.width, top + 3))
            for index, (line, bold) in enumerate(lines):
                ink = text_image(line, 36, BODY_FONT, body_color, stroke_width=1 if bold else 0)
                image.alpha_composite(ink, (left, top + index * 52))
        stream = io.BytesIO()
        image.save(stream, "PNG")
        description = "\n".join((mark + " " + rule).strip() for mark, rule in group)
        if len(description) > 1024:
            description = group[0][1] if len(group) == 1 else description[:1021] + "…"
        result.append((stream.getvalue(), description))
    return result


def numbered_steps(body):
    """Recognize numbered journey blocks without discarding arbitrary custom content."""
    matches = list(
        re.finditer(
            r"(?ms)^\*\*(\d+)\s*[·.]\s+([^\n]+?)\*\*\s*\n"
            r"(.*?)(?=^\*\*\d+\s*[·.]|\Z)",
            body.strip(),
        )
    )
    if not matches or "".join(match[0] for match in matches).strip() != body.strip():
        return None
    return (
        [match[2] + "\n" + match[3].strip() for match in matches],
        [match[1] + " ·" for match in matches],
    )
