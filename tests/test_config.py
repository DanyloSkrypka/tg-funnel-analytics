import pytest

import run_bot
from funnel.config import Settings


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("PAYMENT_MODE", "Stars")
    monkeypatch.setenv("PRICE_STARS", "199")
    monkeypatch.setenv("ADMIN_IDS", "1, 2")
    monkeypatch.setenv("BOT_USERNAME", "@my_bot")
    monkeypatch.setenv("HASH_USER_IDS", "0")
    s = Settings.from_env()
    assert (s.payment_mode, s.price_stars, s.admin_ids, s.bot_username, s.hash_user_ids) == \
           ("stars", 199, {1, 2}, "my_bot", False)


def test_bad_payment_mode(monkeypatch):
    monkeypatch.setenv("PAYMENT_MODE", "card")
    with pytest.raises(ValueError):
        Settings.from_env()


async def test_run_bot_refuses_without_token(monkeypatch, capsys):
    monkeypatch.setattr(run_bot, "load_dotenv", lambda: None)
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    assert await run_bot.main() == 1
    assert "BOT_TOKEN is empty" in capsys.readouterr().out
