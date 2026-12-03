"""Shared compact custom-palette panel for dashboard embed editors."""

from html import escape

from ky_bot.design.metallic import PALETTE_FIELDS


def palette_controls(values, render_field):
    swatches, editors, chips = [], [], []
    for key, label in PALETTE_FIELDS.items():
        value = values.get(key) or ""
        swatches.append(
            f'<button type="button" class="button" data-palette-swatch="{key}">'
            f"<i></i>{label}<span>{escape(value) or 'Automatic'}</span></button>"
        )
        editors.append(f'<div data-palette-editor="{key}">{render_field(key, label, value)}</div>')
        chips.append(f'<span data-preview-color="{key}" role="img" aria-label="{label}"></span>')
    return (
        '<section class="contest-palette"><div class="contest-palette-grid" data-shared-palette>'
        '<div class="contest-swatches" data-contest-swatches hidden>'
        + "".join(swatches)
        + '<p>Choose a swatch to edit it.</p></div><div class="contest-palette-editors">'
        + "".join(editors)
        + '</div><div class="contest-palette-review">'
        '<p class="palette-preview-label">Palette preview</p>'
        '<div class="contest-palette-colors" data-palette-colors hidden>'
        + "".join(chips)
        + "</div><p>Your colors appear in the panel preview. "
        "Use the save controls below to keep your changes.</p></div></div></section>"
    )
