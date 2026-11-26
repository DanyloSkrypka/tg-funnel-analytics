import pytest

from funnel.sources import DIRECT, INVALID, make_link, parse_start_payload, platform_of, validate_tag


@pytest.mark.parametrize("raw,expected", [
    (None, DIRECT), ("", DIRECT), ("   ", DIRECT),
    ("ig_reel_12", "ig_reel_12"), ("IG_Reel_12", "ig_reel_12"), ("tt-bio", "tt-bio"),
    ("ig reel 12", INVALID), ("ig_reel%2012", INVALID), ("x" * 65, INVALID), ("рілс", INVALID),
])
def test_parse_start_payload(raw, expected):
    assert parse_start_payload(raw) == expected


@pytest.mark.parametrize("tag,platform", [
    ("ig_reel_12", "Instagram"), ("tt_bio", "TikTok"), ("yt_desc", "YouTube"),
    ("tg_channel_post", "Telegram"), ("x_thread_3", "X"), ("partner_anna", "Other"),
    (DIRECT, "Direct"), (INVALID, "Invalid link"),
])
def test_platform_of(tag, platform):
    assert platform_of(tag) == platform


def test_make_link():
    assert make_link("@your_funnel_bot", "IG_Reel_12") == "https://t.me/your_funnel_bot?start=ig_reel_12"


@pytest.mark.parametrize("bad", ["", "ig reel", "ig#1", "a" * 65, "direct", "invalid", "ссылка"])
def test_validate_tag_rejects(bad):
    with pytest.raises(ValueError):
        validate_tag(bad)


def test_64_chars_is_the_limit():
    assert validate_tag("a" * 64) == "a" * 64


def test_bad_bot_username():
    with pytest.raises(ValueError):
        make_link("my bot", "tt_bio")
