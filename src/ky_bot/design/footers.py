"""Layered footer rendering; uploaded images are processed in memory only."""

import io
import warnings
from importlib.resources import files
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageOps

from ky_bot.design.typography import TAGLINE, TypographyError, text_mask

SIZE = (2176, 320)
SLOGAN = TAGLINE
STYLES = ("silver_neon", "gold", "dark_silver", "red_iridescent")
MAX_UPLOAD = 8 * 1024 * 1024
MAX_PIXELS = 16_000_000


class FooterError(ValueError):
    """An actionable, safe-to-display input error."""


def read_upload(data: bytes, *, icon: bool = False) -> Image.Image:
    if not data or len(data) > MAX_UPLOAD:
        raise FooterError("Use an image under 8 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                if source.format not in {"PNG", "JPEG", "WEBP"}:
                    raise FooterError("Use a PNG, JPEG, or WebP image.")
                if source.width * source.height > MAX_PIXELS or max(source.size) > 8192:
                    raise FooterError("Use an image up to 16 megapixels and 8192 pixels per side.")
                if getattr(source, "n_frames", 1) != 1:
                    raise FooterError("Use a still image rather than an animated image.")
                image = ImageOps.exif_transpose(source).convert("RGBA")
                image.load()
    except FooterError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise FooterError("That image could not be opened. Try a PNG, JPEG, or WebP.") from None
    if icon:
        alpha = image.getchannel("A")
        if alpha.getextrema()[0] == 255:
            raise FooterError("For an icon, upload a PNG or WebP with a transparent background.")
        bounds = alpha.getbbox()
        if bounds is None:
            raise FooterError("That icon is completely transparent.")
        image = image.crop(bounds)
    return image


def asset(name: str) -> Image.Image:
    with files("ky_bot.design").joinpath("assets", "footer", name).open("rb") as stream:
        return Image.open(stream).copy()


def capsule() -> Image.Image:
    mask = Image.new("L", (SIZE[0] * 3, SIZE[1] * 3))
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, SIZE[0] * 3 - 1, SIZE[1] * 3 - 1), radius=24, fill=255
    )
    return mask.resize(SIZE, Image.Resampling.LANCZOS)


FRAME_INSET = 10
# Wide header galleries lose a few pixels at each side when Discord scales to fit.
HEADER_SIDE_INSET = 16
FRAME_MATTE = (8, 9, 11, 255)


def frame_layer(size, color, *, radius=8, matte=False, side_inset=FRAME_INSET):
    """Draw a uniform outline and optionally mask the artwork outside it."""
    width, height = size
    inset = FRAME_INSET
    frame = Image.new("RGBA", size, FRAME_MATTE if matte else (0, 0, 0, 0))
    ImageDraw.Draw(frame).rounded_rectangle(
        (side_inset, inset, width - 1 - side_inset, height - 1 - inset),
        radius=radius,
        fill=(0, 0, 0, 0),
        outline=color,
        width=3,
    )
    return frame


def rectangular_frame(
    style: str,
    size: tuple[int, int],
    *,
    radius: int = 8,
    matte: bool = False,
    side_inset: int = FRAME_INSET,
) -> Image.Image:
    """A quiet, proportionate outline that matches the illustrated floral collection."""
    from ky_bot.design.collection import COLOURS

    from .metallic import base_color

    if style not in STYLES:
        raise FooterError("Choose silver neon, gold, dark silver, or iridescent red.")
    return frame_layer(
        size, base_color(COLOURS[style]), radius=radius, matte=matte, side_inset=side_inset
    )


def metal(mask: Image.Image, style: str, *, sheen: float = 1.0) -> Image.Image:
    """Apply a standard iridescent finish without changing the supplied glyph alpha."""
    palettes = {
        "gold": ("#88631B", "#E9BD68", "#FFF0BC"),
        "dark_silver": ("#707988", "#A5ADBA", "#DEDBE6"),
        "silver_neon": ("#677b99", "#d5e1f0", "#ffffff"),
        "red_iridescent": ("#240A35", "#961B4A", "#DB8EB4"),
    }
    low, mid, high = palettes[style]
    high = tuple(
        round(base + (highlight - base) * sheen)
        for base, highlight in zip(ImageColor.getrgb(mid), ImageColor.getrgb(high))
    )
    h = mask.height
    ramp = Image.new("L", (1, h))
    anchors = [(0, 100), (0.25, 205), (0.43, 255), (0.51, 100), (0.68, 195), (1, 80)]
    values = []
    for y in range(h):
        f = y / max(1, h - 1)
        for (a, av), (b, bv) in zip(anchors, anchors[1:]):
            if a <= f <= b:
                values.append(round(av + (bv - av) * (f - a) / (b - a)))
                break
    ramp.putdata(values)
    colored = ImageOps.colorize(ramp.resize(mask.size), low, high, mid=mid).convert("RGBA")
    if style in STYLES:
        stops = [
            (255, 184, 221),
            (206, 184, 255),
            (165, 217, 255),
            (172, 255, 226),
            (255, 236, 172),
            (255, 184, 221),
        ]
        if style == "red_iridescent":
            stops = [
                (95, 24, 115),
                (184, 29, 68),
                (125, 43, 142),
                (218, 87, 128),
                (83, 30, 112),
                (179, 37, 87),
                (211, 119, 157),
            ]
        elif style == "gold":
            stops = [
                (255, 205, 136),
                (245, 193, 162),
                (220, 203, 246),
                (242, 226, 170),
                (255, 213, 137),
            ]
        elif style == "dark_silver":
            stops = [
                (153, 166, 188),
                (179, 164, 190),
                (141, 173, 180),
                (181, 183, 194),
                (158, 170, 194),
            ]
        tint = Image.new("RGBA", (mask.width, 1))
        values = []
        for x in range(mask.width):
            position = x / max(1, mask.width - 1) * (len(stops) - 1)
            index = min(int(position), len(stops) - 2)
            fraction = position - index
            values.append(
                tuple(round(a + (b - a) * fraction) for a, b in zip(stops[index], stops[index + 1]))
                + (255,)
            )
        tint.putdata(values)
        colored = Image.blend(colored, tint.resize(mask.size), 0.2)
    colored.putalpha(mask)
    result = Image.new("RGBA", mask.size)
    if style == "dark_silver":
        bevel = ImageChops.subtract(mask.filter(ImageFilter.MaxFilter(3)), mask)
        edge = Image.new("RGBA", mask.size, "#c7d2df")
        edge.putalpha(bevel.point(lambda x: x * 0.65 * sheen))
        result.alpha_composite(edge)
    result.alpha_composite(colored)
    result.putalpha(mask)
    from .metallic import tint

    return tint(result)


def text_ink(mask: Image.Image, style: str, text_color: str | None = None) -> Image.Image:
    """Keep metallic reflections in both preset and custom-colored lettering."""
    from ky_bot.design.text_colour import text_colour

    custom_color = text_colour(text_color)
    if custom_color:
        from ky_bot.design.image_text import metallic_ink

        return metallic_ink(mask, style, custom_color)
    return metal(mask, style)


def slogan_mask(text: str, font_path: Path | None) -> Image.Image:
    if text == SLOGAN:
        return asset("slogan.png").convert("L")
    try:
        return text_mask(text, font_path=font_path)
    except TypographyError as exc:
        raise FooterError(str(exc)) from None


def overlay(
    style: str,
    *,
    slogan: str = SLOGAN,
    left_icon: bytes | None = None,
    right_icon: bytes | None = None,
    icon_scale: int = 100,
    font_path: Path | None = None,
    text_color: str | None = None,
    matte: bool = False,
) -> Image.Image:
    if style not in STYLES:
        raise FooterError("Choose silver neon, gold, dark silver, or iridescent red.")
    if not 60 <= icon_scale <= 120:
        raise FooterError("Icon size must be between 60 and 120 percent.")
    result = rectangular_frame(style, SIZE, matte=matte)
    for data, cx in ((left_icon, 206), (right_icon, 1970)):
        if data is None:
            icon = asset(f"{style}_icon.png").convert("RGBA")
            icon = ImageOps.contain(
                icon,
                (round(220 * icon_scale / 100), round(150 * icon_scale / 100)),
                Image.Resampling.LANCZOS,
            )
            result.alpha_composite(icon, (cx - icon.width // 2, 160 - icon.height // 2))
            continue
        mask = read_upload(data, icon=True).getchannel("A")
        limit = (round(220 * icon_scale / 100), round(150 * icon_scale / 100))
        mask = ImageOps.contain(mask, limit, Image.Resampling.LANCZOS)
        layer = Image.new("L", SIZE)
        layer.paste(mask, (cx - mask.width // 2, 160 - mask.height // 2))
        result.alpha_composite(metal(layer, style))
    from ky_bot.design.text_colour import text_colour

    try:
        text_color = text_colour(text_color)
    except ValueError as exc:
        raise FooterError(str(exc)) from None
    if slogan == SLOGAN:
        lettering = asset(f"{style}_slogan.png").convert("RGBA")
        if text_color:
            from .image_text import metallic_ink

            lettering = metallic_ink(lettering.getchannel("A"), style, text_color)
        result.alpha_composite(lettering)
        return result
    mask = slogan_mask(slogan, font_path)
    layer = Image.new("L", SIZE)
    layer.paste(mask, ((SIZE[0] - mask.width) // 2, (SIZE[1] - mask.height) // 2))
    if text_color:
        from .image_text import metallic_ink

        lettering = metallic_ink(layer, style, text_color)
        result.alpha_composite(lettering)
    else:
        result.alpha_composite(metal(layer, style))
    return result


def centered_overlay(
    style: str,
    size: tuple[int, int],
    *,
    framed: bool = False,
    icon_scale: int = 100,
    matte: bool = False,
) -> Image.Image:
    """Center the approved finish-specific icon, preserving its metallic artwork."""
    if style not in STYLES or not 60 <= icon_scale <= 120:
        raise FooterError("Choose a finish and an icon size from 60 to 120 percent.")
    result = rectangular_frame(style, size, matte=matte) if framed else Image.new("RGBA", size)
    from .metallic import active_palette, tint

    icon = asset(f"{style}_icon.png").convert("RGBA")
    if active_palette() is not None:
        # The dark-silver source puts most opaque details below the palette's base stop.
        # Lift its mids before recoloring; preserve the original silhouette and alpha.
        light = ImageOps.grayscale(icon).point(lambda value: round(255 * (value / 255) ** 0.4))
        icon = Image.merge("RGBA", (light, light, light, icon.getchannel("A")))
    icon = tint(icon)
    icon = icon.crop(icon.getchannel("A").getbbox())
    limit = round(size[1] * 0.58 * icon_scale / 100)
    icon = ImageOps.contain(icon, (limit, limit), Image.Resampling.LANCZOS)
    result.alpha_composite(icon, ((size[0] - icon.width) // 2, (size[1] - icon.height) // 2))
    return result


def render_footer(
    background: bytes,
    style: str,
    *,
    crop_x: int = 50,
    crop_y: int = 50,
    dim: int = 20,
    centered: bool = False,
    framed: bool = False,
    **branding,
) -> bytes:
    if not all(0 <= value <= 100 for value in (crop_x, crop_y)) or not 0 <= dim <= 80:
        raise FooterError("Crop positions must be 0–100 and dimming must be 0–80.")
    image = read_upload(background)
    # Fill the rectangle to its edges so artwork and text share a consistent left edge.
    image = ImageOps.fit(
        image, SIZE, Image.Resampling.LANCZOS, centering=(crop_x / 100, crop_y / 100)
    )
    image.alpha_composite(Image.new("RGBA", image.size, (0, 0, 0, round(255 * dim / 100))))
    result = Image.new("RGBA", SIZE)
    result.alpha_composite(image, (0, 0))
    from ky_bot.design.text_colour import text_colour

    try:
        branding["text_color"] = text_colour(branding.get("text_color"))
    except ValueError as exc:
        raise FooterError(str(exc)) from None
    result.putalpha(ImageChops.multiply(result.getchannel("A"), capsule()))
    result.alpha_composite(
        centered_overlay(
            style, SIZE, framed=framed, icon_scale=branding.get("icon_scale", 100), matte=framed
        )
        if centered
        else overlay(style, matte=True, **branding)
    )
    output = io.BytesIO()
    result.save(output, format="PNG")
    return output.getvalue()
