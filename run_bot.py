"""Start the bot (long polling). Copy .env.example to .env and fill BOT_TOKEN first.

    python run_bot.py
"""
from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot
from aiogram.types import BotCommand
from dotenv import load_dotenv

from funnel.bot import App, build_dispatcher, default_props
from funnel.config import Settings
from funnel.store import Store
from funnel.tracker import CsvSink, SheetsSync, Tracker


async def main() -> int:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    s = Settings.from_env()
    if not s.bot_token:
        print("BOT_TOKEN is empty. Copy .env.example to .env and set it (from @BotFather).")
        return 1
    if s.sheets_url and not s.sheets_secret:
        print("SHEETS_WEBHOOK_URL is set but SHEETS_SECRET is empty.")
        return 1
    store = Store(s.db_path)
    sheets = (SheetsSync(store, s.sheets_url, s.sheets_secret, hash_ids=s.hash_user_ids,
                         salt=s.hash_salt) if s.sheets_url else None)
    tracker = Tracker(store, csv_sink=CsvSink(s.csv_path) if s.csv_path else None, sheets=sheets)
    app = App(s, store, tracker)
    bot = Bot(s.bot_token, default=default_props())
    dp = build_dispatcher(app)
    await bot.set_my_commands([BotCommand(command="start", description="Start"),
                               BotCommand(command="paysupport", description="Payment support")])
    flusher = asyncio.create_task(tracker.run_periodic_flush())
    logging.info("payment mode: %s, sinks: sqlite%s%s", s.payment_mode,
                 " + csv" if s.csv_path else "", " + sheets" if sheets else "")
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        flusher.cancel()
        await tracker.drain()
        await bot.session.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
