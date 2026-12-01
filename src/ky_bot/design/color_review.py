"""Visual swatches and confirm-before-save HEX controls for Discord menus."""

import io

import discord
from PIL import Image, ImageDraw

from ky_bot.errors import send_private
from ky_bot.views.media import NoAltMediaGalleryItem

from .collection import COLOURS
from .text_colour import text_colour

PRESETS = {
    "Silver Neon": COLOURS["silver_neon"],
    "Dark Silver": COLOURS["dark_silver"],
    "Gold": COLOURS["gold"],
    "Iridescent Red": COLOURS["red_iridescent"],
}
HEX_FIELDS = {
    "accent": "Accent",
    "color": "Color",
    "text_color": "Lettering",
    "line_color": "Rule",
    "header_text_color": "Header text",
    "footer_text_color": "Footer text",
}
FILENAME = "ky-color-swatches.png"


def swatches(custom=None):
    rows = list(PRESETS.items()) + list((custom or {}).items())
    image = Image.new("RGB", (672, 130 * ((len(rows) + 3) // 4)), "#161A22")
    draw = ImageDraw.Draw(image)
    for index, (name, color) in enumerate(rows):
        x, y = index % 4 * 168 + 10, index // 4 * 130 + 8
        draw.rounded_rectangle((x, y, x + 147, y + 72), radius=8, fill=color, outline="#96A1B3")
        draw.text((x, y + 81), name, fill="#F4F5FC", font_size=15)
        draw.text((x, y + 103), color, fill="#CAD4E3", font_size=14)
    output = io.BytesIO()
    image.save(output, "PNG")
    output.seek(0)
    return discord.File(output, filename=FILENAME)


async def show_swatches(interaction):
    file = swatches()
    try:
        await interaction.response.send_message("KY BOT color presets", file=file, ephemeral=True)
    finally:
        file.close()


def swatch_row():
    button = discord.ui.Button(label="Preset swatches")
    button.callback = show_swatches
    return discord.ui.ActionRow(button)


def swatch_option():
    return discord.SelectOption(label="View preset swatches", value="__swatches")


class ColorReview(discord.ui.LayoutView):
    def __init__(self, owner, confirm):
        super().__init__(timeout=300)
        self.owner, self.confirm = owner, confirm
        panel = discord.ui.Container()
        panel.add_item(discord.ui.TextDisplay("**COLOR PREVIEW**\nSave to keep these changes."))
        panel.add_item(discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://" + FILENAME)))
        save = discord.ui.Button(label="Save colors", style=discord.ButtonStyle.success)
        discard = discord.ui.Button(label="Discard")
        save.callback, discard.callback = self.save, self.discard
        panel.add_item(discord.ui.ActionRow(save, discard))
        self.add_item(panel)

    async def interaction_check(self, interaction):
        return interaction.user.id == self.owner

    async def save(self, interaction):
        self.stop()
        try:
            await self.confirm(interaction)
        except ValueError as error:
            await send_private(interaction, str(error))

    async def discard(self, interaction):
        view = discord.ui.LayoutView(timeout=1)
        view.add_item(discord.ui.TextDisplay("Color changes discarded."))
        await interaction.response.edit_message(view=view, attachments=[])
        self.stop()


async def preview_hex(interaction, values, confirm, *, fields=HEX_FIELDS):
    """Return whether supplied HEX colors require a separate confirmation."""
    colors = {label: text_colour(values[key]) for key, label in fields.items() if values.get(key)}
    if not colors:
        return False
    view = ColorReview(interaction.user.id, confirm)
    file = swatches(colors)
    try:
        if interaction.response.is_done():
            await interaction.followup.send(view=view, file=file, ephemeral=True)
        else:
            await interaction.response.send_message(view=view, file=file, ephemeral=True)
    finally:
        file.close()
    return True
