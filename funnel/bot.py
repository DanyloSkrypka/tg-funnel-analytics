"""aiogram 3 handlers: deep-link /start -> language -> free chapter -> PDF -> checkout -> Stars."""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice,
    Message, PreCheckoutQuery,
)

from . import report
from .config import Settings
from .sources import DIRECT, parse_start_payload
from .store import Store
from .texts import LANGS, t
from .tracker import Tracker

log = logging.getLogger("funnel.bot")
ROOT = Path(__file__).resolve().parent.parent


@dataclass
class App:
    settings: Settings
    store: Store
    tracker: Tracker
    assets: Path = ROOT / "assets"

    @property
    def sample_pdf(self) -> Path:
        return self.assets / "sample-chapter.pdf"

    @property
    def book_pdf(self) -> Path:
        return self.assets / "full-book.pdf"


def default_props() -> DefaultBotProperties:
    return DefaultBotProperties(parse_mode="HTML")


def kb(*rows: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=data) for text, data in row] for row in rows])


def menu_kb(app: App, lang: str | None) -> InlineKeyboardMarkup:
    return kb([(t(lang, "btn_free"), "free")],
              [(t(lang, "btn_buy", price=app.settings.price_stars), "buy")])


def ensure_user(app: App, user_id: int) -> str | None:
    """Callbacks can arrive from users we never saw (DB reset, old message). Keep them countable."""
    u = app.store.get_user(user_id)
    if u is None:
        app.store.touch_user(user_id, DIRECT, app.tracker.clock())
        return None
    return u.lang


def invoice_payload(app: App, user_id: int) -> str:
    return f"{app.settings.product_id}:{user_id}"


async def on_start(message: Message, command: CommandObject, app: App) -> None:
    uid = message.from_user.id
    tag = parse_start_payload(command.args)
    is_new = app.store.touch_user(uid, tag, app.tracker.clock())
    app.tracker.track(uid, "start", meta={"tag": tag, "new": is_new})
    lang = app.store.get_user(uid).lang
    if lang:
        await message.answer(t(lang, "menu"), reply_markup=menu_kb(app, lang))
        return
    await message.answer(t("en", "choose_lang") + "\n" + t("uk", "choose_lang"),
                         reply_markup=kb([(name, f"lang:{code}") for code, name in LANGS.items()]))


async def on_lang(cb: CallbackQuery, app: App) -> None:
    code = cb.data.split(":", 1)[1]
    if code not in LANGS:
        await cb.answer()
        return
    ensure_user(app, cb.from_user.id)
    app.store.set_lang(cb.from_user.id, code)
    app.tracker.track(cb.from_user.id, "language", meta={"lang": code})
    await cb.answer()
    await cb.message.edit_text(t(code, "menu"), reply_markup=menu_kb(app, code))


async def on_free(cb: CallbackQuery, app: App) -> None:
    lang = ensure_user(app, cb.from_user.id)
    app.tracker.track(cb.from_user.id, "free_open")
    await cb.answer()
    await cb.message.answer(t(lang, "free"), reply_markup=kb(
        [(t(lang, "btn_file"), "file")],
        [(t(lang, "btn_buy", price=app.settings.price_stars), "buy")]))


async def on_file(cb: CallbackQuery, bot: Bot, app: App) -> None:
    lang = ensure_user(app, cb.from_user.id)
    await cb.answer()
    await bot.send_document(cb.from_user.id, FSInputFile(app.sample_pdf, "chapter-1-sample.pdf"),
                            caption=t(lang, "file_caption"))
    app.tracker.track(cb.from_user.id, "file_download")
    await bot.send_message(cb.from_user.id, t(lang, "after_file"), reply_markup=kb(
        [(t(lang, "btn_buy", price=app.settings.price_stars), "buy")]))


async def on_buy(cb: CallbackQuery, bot: Bot, app: App) -> None:
    uid = cb.from_user.id
    lang = ensure_user(app, uid)
    await cb.answer()
    s = app.settings
    if app.store.owns(uid, s.product_id):
        await bot.send_message(uid, t(lang, "already"))
        await send_book(bot, app, uid, lang)
        return
    app.tracker.track(uid, "checkout", meta={"mode": s.payment_mode})
    if s.payment_mode == "stars":
        # Digital goods in Telegram: currency XTR, provider token empty, exactly one price.
        await bot.send_invoice(
            chat_id=uid, title=t(lang, "invoice_title"), description=t(lang, "invoice_desc"),
            payload=invoice_payload(app, uid), currency="XTR", provider_token="",
            prices=[LabeledPrice(label=t(lang, "invoice_label"), amount=s.price_stars)])
    else:
        await bot.send_message(uid, t(lang, "demo_invoice"), reply_markup=kb(
            [(t(lang, "btn_demo_pay", price=s.price_stars), "demo_pay")]))


async def on_pre_checkout(q: PreCheckoutQuery, app: App) -> None:
    """Telegram waits max 10 s for this answer; only cheap checks here."""
    s = app.settings
    ok = (q.currency == "XTR" and q.total_amount == s.price_stars
          and q.invoice_payload == invoice_payload(app, q.from_user.id)
          and not app.store.owns(q.from_user.id, s.product_id))
    if ok:
        await q.answer(ok=True)
    else:
        log.warning("pre-checkout rejected: %s %s %s", q.from_user.id, q.invoice_payload,
                    q.total_amount)
        await q.answer(ok=False, error_message="This invoice is outdated. Tap Buy again.")


async def on_paid(message: Message, bot: Bot, app: App) -> None:
    sp = message.successful_payment
    await deliver(bot, app, message.from_user.id, sp.telegram_payment_charge_id,
                  sp.total_amount, mode="stars")


async def on_demo_pay(cb: CallbackQuery, bot: Bot, app: App) -> None:
    await cb.answer()
    if app.settings.payment_mode != "demo":   # never accept fake payments in production
        return
    ensure_user(app, cb.from_user.id)
    if app.store.owns(cb.from_user.id, app.settings.product_id):
        await send_book(bot, app, cb.from_user.id, app.store.get_user(cb.from_user.id).lang)
        return
    await deliver(bot, app, cb.from_user.id, f"demo-{uuid.uuid4().hex[:12]}",
                  app.settings.price_stars, mode="demo")


async def deliver(bot: Bot, app: App, uid: int, charge_id: str, stars: int, mode: str) -> None:
    lang = ensure_user(app, uid)
    touch = app.store.get_user(uid).last_source
    if app.store.record_purchase(charge_id, uid, app.settings.product_id, stars,
                                 app.tracker.clock(), touch_source=touch):
        app.tracker.track(uid, "purchase", value=stars,
                          meta={"charge_id": charge_id, "mode": mode})
    try:
        await bot.send_message(uid, t(lang, "paid"))
        await send_book(bot, app, uid, lang)
    except TelegramAPIError as exc:
        # The payment is recorded; the buyer gets the file again by tapping Buy.
        log.error("paid but delivery failed: user %s charge %s: %s", uid, charge_id, exc)


async def send_book(bot: Bot, app: App, uid: int, lang: str | None) -> None:
    await bot.send_document(uid, FSInputFile(app.book_pdf, "focus-in-30-days.pdf"),
                            caption=t(lang, "book_caption"))


async def on_paysupport(message: Message, app: App) -> None:
    lang = ensure_user(app, message.from_user.id)
    app.tracker.track(message.from_user.id, "paysupport")
    await message.answer(t(lang, "paysupport", contact=app.settings.support_contact))


async def on_stats(message: Message, app: App) -> None:
    if message.from_user.id not in app.settings.admin_ids:
        return
    rows, total = report.build(app.store)
    await message.answer(report.to_telegram(rows, total))


async def on_refund(message: Message, command: CommandObject, bot: Bot, app: App) -> None:
    if message.from_user.id not in app.settings.admin_ids:
        return
    charge_id = (command.args or "").strip()
    p = app.store.get_purchase(charge_id) if charge_id else None
    if p is None or p["refunded"]:
        await message.answer("Usage: /refund &lt;charge_id&gt; (unknown or already refunded)")
        return
    if not charge_id.startswith("demo-"):     # a real Stars charge: refund through Telegram
        try:
            await bot.refund_star_payment(user_id=p["user_id"],
                                          telegram_payment_charge_id=charge_id)
        except TelegramAPIError as exc:
            await message.answer(f"Telegram refused the refund: {exc.message}")
            return
    app.store.mark_refunded(charge_id)
    # Credit the refund to the same source as the sale, even if the user came back since.
    app.tracker.track(p["user_id"], "refund", value=-p["stars"], meta={"charge_id": charge_id},
                      touch_source=p["touch_source"])
    await message.answer(f"Refunded {p['stars']} ⭐ to user {p['user_id']}.")


def build_router() -> Router:
    r = Router(name="funnel")
    r.message.register(on_start, CommandStart())
    r.callback_query.register(on_lang, F.data.startswith("lang:"))
    r.callback_query.register(on_free, F.data == "free")
    r.callback_query.register(on_file, F.data == "file")
    r.callback_query.register(on_buy, F.data == "buy")
    r.pre_checkout_query.register(on_pre_checkout)
    r.message.register(on_paid, F.successful_payment)
    r.callback_query.register(on_demo_pay, F.data == "demo_pay")
    r.message.register(on_paysupport, Command("paysupport"))
    r.message.register(on_stats, Command("stats"))
    r.message.register(on_refund, Command("refund"))
    return r


def build_dispatcher(app: App) -> Dispatcher:
    dp = Dispatcher()
    dp["app"] = app
    dp.include_router(build_router())
    return dp
