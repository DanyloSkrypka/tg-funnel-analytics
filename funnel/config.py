"""Settings from environment variables (.env). See .env.example."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(v: str | None, default: bool = False) -> bool:
    if v is None or v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    bot_token: str = ""
    bot_username: str = "your_funnel_bot"
    payment_mode: str = "demo"              # "stars" = real Telegram Stars invoice, "demo" = fake pay button
    price_stars: int = 250
    product_id: str = "ebook_v1"
    db_path: str = "data/funnel.db"
    csv_path: str = ""                      # optional: also append every event to this CSV
    sheets_url: str = ""                    # Apps Script web app URL (.../exec)
    sheets_secret: str = ""
    hash_user_ids: bool = True              # send a salted hash instead of the Telegram id to Sheets
    hash_salt: str = "change-me"
    admin_ids: set[int] = field(default_factory=set)
    support_contact: str = "@your_support"
    star_usd: float = 0.013                 # approx. payout value of 1 Star; check the current rate

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ.get
        mode = (e("PAYMENT_MODE") or "demo").strip().lower()
        if mode not in ("stars", "demo"):
            raise ValueError("PAYMENT_MODE must be 'stars' or 'demo'")
        return cls(
            bot_token=e("BOT_TOKEN", ""),
            bot_username=e("BOT_USERNAME", "your_funnel_bot").lstrip("@"),
            payment_mode=mode,
            price_stars=int(e("PRICE_STARS", "250")),
            product_id=e("PRODUCT_ID", "ebook_v1"),
            db_path=e("DB_PATH", "data/funnel.db"),
            csv_path=e("CSV_PATH", ""),
            sheets_url=e("SHEETS_WEBHOOK_URL", ""),
            sheets_secret=e("SHEETS_SECRET", ""),
            hash_user_ids=_bool(e("HASH_USER_IDS"), True),
            hash_salt=e("HASH_SALT", "change-me"),
            admin_ids={int(x) for x in (e("ADMIN_IDS") or "").replace(" ", "").split(",") if x},
            support_contact=e("SUPPORT_CONTACT", "@your_support"),
            star_usd=float(e("STAR_USD", "0.013")),
        )
