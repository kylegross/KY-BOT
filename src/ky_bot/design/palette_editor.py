"""Private, non-persisting color previews shared by standard artwork editors."""

import asyncio
import io
from inspect import iscoroutinefunction

import discord

from ky_bot.errors import report_error, send_private
from ky_bot.views.media import NoAltMediaGalleryItem

from .metallic import PALETTE_FIELDS, parse_palette, resolved_palette

CREATE_PALETTE = discord.SelectOption(label="Create custom colors…", value="__custom_palette")


def palette_repository(interaction):
    return getattr(
        getattr(getattr(interaction, "client", None), "server_settings", None), "repository", None
    )


async def load_palettes(interaction):
    getter = getattr(palette_repository(interaction), "get_palettes", None)
    return await getter(interaction.guild_id) if iscoroutinefunction(getter) else {}


def named_palettes(palettes, current=None):
    options = {}
    for name, palette in palettes.items():
        value = f"palette:{name}"
        options[value] = (
            discord.SelectOption(
                label=name,
                value=value,
                description=palette["base"],
                default=palette == current,
            ),
            palette,
        )
        if palette == current:
            current = None
    return options


class NamePalette(discord.ui.Modal, title="Name this color palette"):
    name = discord.ui.TextInput(
        label="Palette name", max_length=40, placeholder="Example: Rose Quartz"
    )

    def __init__(self, review, interaction, repository):
        super().__init__()
        self.review, self.repository = review, repository
        self.owner, self.guild = interaction.user.id, interaction.guild_id

    async def on_submit(self, interaction):
        if interaction.user.id != self.owner or interaction.guild_id != self.guild:
            return
        async with self.review.naming_lock:
            if self.review.is_finished() or not await self.review.allowed(interaction):
                return
            try:
                await self.repository.add_palette(self.guild, self.name.value, self.review.palette)
            except ValueError as error:
                return await send_private(interaction, str(error))
            self.review.stop()
            await self.review.commit(interaction, self.review.palette)

    async def on_error(self, interaction, error):
        if isinstance(error, ValueError):
            await send_private(interaction, str(error))
        else:
            await report_error(interaction, error)


def palette_defaults(config, part):
    current = config.get(part + "_palette")
    if current is None and part == "footer":
        current = config.get("header_palette")
    return dict(current) if current else None


class PaletteModal(discord.ui.Modal):
    def __init__(
        self,
        current,
        render,
        commit,
        allowed,
        *,
        title="Choose KY BOT colors",
        save_label="Save colors",
    ):
        super().__init__(title=title)
        self.render, self.commit, self.allowed = render, commit, allowed
        self.save_label = save_label
        self.fields = {}
        for key, label in PALETTE_FIELDS.items():
            field = discord.ui.TextInput(
                label=f"{label} HEX" if key == "base" else f"{label} HEX (blank = automatic)",
                placeholder="#7B2CBF" if key == "base" else None,
                default=(current or {}).get(key) or "",
                required=key == "base",
                max_length=7,
            )
            self.fields[key] = field
            self.add_item(field)

    async def on_submit(self, i):
        if not await self.allowed(i):
            return
        palette = parse_palette({key: field.value for key, field in self.fields.items()})
        await i.response.defer(ephemeral=True, thinking=True)
        images = await asyncio.to_thread(self.render, palette)
        view = PaletteReview(
            palette, images, self.commit, self.allowed, save_label=self.save_label, reuse=True
        )
        files = [discord.File(io.BytesIO(data), filename=name) for name, data in images]
        try:
            await i.edit_original_response(
                view=view, attachments=files, allowed_mentions=discord.AllowedMentions.none()
            )
        finally:
            for file in files:
                file.close()

    async def on_error(self, i, error):
        if isinstance(error, ValueError):
            await send_private(i, str(error))
        else:
            await report_error(i, error)


class PaletteReview(discord.ui.LayoutView):
    def __init__(self, palette, images, commit, allowed, *, save_label="Save colors", reuse=False):
        super().__init__(timeout=600)
        self.palette, self.commit, self.allowed = palette, commit, allowed
        self.reuse = reuse
        self.naming_lock = asyncio.Lock()
        resolved = resolved_palette(palette)
        panel = discord.ui.Container(accent_colour=int(palette["base"][1:], 16))
        instruction = (
            "Confirm to name this palette and make it available in this server’s artwork editors."
            if reuse
            else "Preview only. Use the button below to keep these colors, or discard them."
        )
        panel.add_item(
            discord.ui.TextDisplay(
                f"**COLOR PREVIEW**\n{instruction}\n"
                + " · ".join(
                    PALETTE_FIELDS[key] + ": #" + "".join(f"{c:02X}" for c in rgb)
                    for key, rgb in resolved.items()
                )
            )
        )
        for name, _ in images:
            panel.add_item(discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://" + name)))
        use = discord.ui.Button(label=save_label, style=discord.ButtonStyle.success)
        cancel = discord.ui.Button(label="Discard", style=discord.ButtonStyle.secondary)
        use.callback, cancel.callback = self.use, self.discard
        panel.add_item(discord.ui.ActionRow(use, cancel))
        self.add_item(panel)

    async def interaction_check(self, i):
        return await self.allowed(i)

    async def use(self, i):
        repository = palette_repository(i) if self.reuse else None
        if iscoroutinefunction(getattr(repository, "add_palette", None)):
            await i.response.send_modal(NamePalette(self, i, repository))
            return
        await self.commit(i, self.palette)
        self.stop()

    async def discard(self, i):
        view = discord.ui.LayoutView(timeout=1)
        view.add_item(discord.ui.TextDisplay("Custom color preview discarded. Nothing was saved."))
        await i.response.edit_message(view=view, attachments=[])
        self.stop()

    async def on_error(self, i, error, item):
        if isinstance(error, ValueError):
            await send_private(i, str(error))
        else:
            await report_error(i, error)
