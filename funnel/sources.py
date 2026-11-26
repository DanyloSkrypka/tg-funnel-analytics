"""Source tags: the label after ?start= in a Telegram deep link.

Telegram allows 1-64 characters from A-Z, a-z, 0-9, "_" and "-" in the start parameter.
We keep tags lowercase so "IG_Reel_12" and "ig_reel_12" are one source in the report.
Convention: <platform>_<placement>[_<id>], e.g. ig_reel_12, tt_bio, yt_desc_0425.
"""
from __future__ import annotations

import re

TAG_RE = re.compile(r"^[a-z0-9_-]{1,64}$")
DIRECT = "direct"      # /start without a tag (bot found by search, forwarded, typed by hand)
INVALID = "invalid"    # tag present but not a valid source (edited/garbled link)

PLATFORMS = {
    "ig": "Instagram",
    "tt": "TikTok",
    "yt": "YouTube",
    "fb": "Facebook",
    "th": "Threads",
    "x": "X",
    "tg": "Telegram",
    "pin": "Pinterest",
    "site": "Website",
    "email": "Email",
    "ads": "Paid ads",
}


def parse_start_payload(args: str | None) -> str:
    """Turn the raw /start argument into a source tag. Never raises."""
    if not args or not args.strip():
        return DIRECT
    tag = args.strip().lower()
    return tag if TAG_RE.match(tag) else INVALID


def platform_of(tag: str) -> str:
    if tag == DIRECT:
        return "Direct"
    if tag == INVALID:
        return "Invalid link"
    return PLATFORMS.get(tag.split("_", 1)[0], "Other")


def validate_tag(tag: str) -> str:
    """Normalize a tag for a new link, or raise ValueError with a human reason."""
    t = tag.strip().lower()
    if not t:
        raise ValueError("empty tag")
    if len(t) > 64:
        raise ValueError(f"{t[:20]}...: {len(t)} chars, Telegram allows 64")
    if not TAG_RE.match(t):
        bad = sorted(set(c for c in t if not re.match(r"[a-z0-9_-]", c)))
        shown = ", ".join("space" if c == " " else repr(c) for c in bad)
        raise ValueError(f"{t!r}: characters not allowed by Telegram: {shown} (use a-z 0-9 _ -)")
    if t in (DIRECT, INVALID):
        raise ValueError(f"{t}: reserved name")
    return t


def make_link(bot_username: str, tag: str) -> str:
    bot = bot_username.lstrip("@").strip()
    if not re.match(r"^[A-Za-z0-9_]{5,32}$", bot):
        raise ValueError(f"bad bot username: {bot_username!r}")
    return f"https://t.me/{bot}?start={validate_tag(tag)}"
