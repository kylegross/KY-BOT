"""Validate spoiler markers without downloading or copying members' media."""

import re
from urllib.parse import urlsplit

MEDIA = re.compile(
    r"\.(?:png|jpe?g|webp|gif|avif|bmp|heic|apng|tiff?|svg|mp4|mov|webm|mkv|"
    r"m4v|avi|mp3|m4a|aac|ogg|opus|wav|flac)(?:[?#]|$)",
    re.I,
)
LINK = re.compile(r"https?://[^\s<>|]+", re.I)
SPOILER = re.compile(r"(?<!\\)\|\|[\s\S]*?(?<!\\)\|\|")


def is_hidden(content, url):
    occurrences = []
    for match in LINK.finditer(content):
        value = match.group().rstrip("|).,!")
        if value == url:
            occurrences.append((match.start(), match.start() + len(value)))
    if not occurrences:
        return False
    spans = [(match.start() + 2, match.end() - 2) for match in SPOILER.finditer(content)]
    return all(any(start <= a and b <= end for start, end in spans) for a, b in occurrences)


def gif_provider(url):
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return None
    return next(
        (
            provider
            for provider in ("tenor.com", "giphy.com")
            if host == provider or host.endswith("." + provider)
        ),
        None,
    )


def violates(message):
    protected_upload = False
    for attachment in message.attachments:
        if getattr(attachment, "is_voice_message", lambda: False)():
            continue
        mime = (attachment.content_type or "").lower()
        if mime.startswith(("image/", "video/", "audio/")) or MEDIA.search(attachment.filename):
            if not attachment.is_spoiler():
                return True
            protected_upload = True
    content = message.content or ""
    urls = {m.group().rstrip("|).,!") for m in LINK.finditer(content)}
    hidden = {url for url in urls if is_hidden(content, url)}
    if any(MEDIA.search(url) or gif_provider(url) for url in urls - hidden):
        return True
    for embed in message.embeds:
        image = getattr(embed.image, "url", None)
        video = getattr(embed.video, "url", None)
        if not (embed.type in ("image", "video", "gifv", "audio") or image or video):
            continue
        sources = {str(value) for value in (embed.url, image, video) if value}
        if not sources:
            continue
        matches = sources & urls
        if matches:
            if matches - hidden:
                return True
            continue
        # Discord can replace a pasted URL with a resolved CDN URL on embed updates.
        if urls and urls == hidden:
            continue
        if not urls and protected_upload:
            continue
        providers = {gif_provider(url) for url in sources} - {None}
        if providers and any(gif_provider(url) in providers for url in hidden):
            # Unwrapped links to these providers were already checked above.
            continue
        return True
    return False
