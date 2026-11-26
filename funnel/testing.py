"""Offline Telegram for tests and the demo simulator.

FakeSession records every Bot API call instead of sending it and returns a plausible
result, so the real aiogram handlers run unchanged with no network and no token.
"""
from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field
from typing import Any

from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import EditMessageText, SendDocument, SendInvoice, SendMessage, TelegramMethod
from aiogram.types import (
    CallbackQuery, Chat, Document, Message, PreCheckoutQuery, SuccessfulPayment, Update, User,
)

from .bot import App, build_dispatcher, default_props

BOT_USER = User(id=7000000001, is_bot=True, first_name="Focus Book", username="your_funnel_bot")


@dataclass
class Sent:
    method: str
    chat_id: int | None
    text: str | None = None
    buttons: list[list[tuple[str, str]]] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)
    message_id: int | None = None


def _buttons(markup) -> list[list[tuple[str, str]]]:
    if markup is None or not hasattr(markup, "inline_keyboard"):
        return []
    return [[(b.text, b.callback_data) for b in row] for row in markup.inline_keyboard]


class FakeSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.log: list[Sent] = []
        self.fail: dict[str, str] = {}     # method name -> error text, to simulate API errors
        self._ids = itertools.count(1000)

    async def close(self) -> None:
        pass

    async def stream_content(self, *a, **kw):  # pragma: no cover
        raise NotImplementedError

    def _msg(self, chat_id: int, mid: int, **extra) -> Message:
        return Message(message_id=mid, date=int(time.time()), chat=Chat(id=chat_id, type="private"),
                       from_user=BOT_USER, **extra)

    async def make_request(self, bot: Bot, method: TelegramMethod, timeout: int | None = None):
        name = type(method).__name__
        chat_id = getattr(method, "chat_id", None)
        rec = Sent(name, chat_id)
        self.log.append(rec)
        if name in self.fail:
            from aiogram.exceptions import TelegramBadRequest
            raise TelegramBadRequest(method=method, message=self.fail[name])
        if isinstance(method, (SendMessage, EditMessageText)):
            rec.text, rec.buttons = method.text, _buttons(method.reply_markup)
            rec.message_id = getattr(method, "message_id", None) or next(self._ids)
            if isinstance(method, EditMessageText):
                return self._msg(chat_id, rec.message_id, text=method.text)
            return self._msg(chat_id, rec.message_id, text=method.text)
        if isinstance(method, SendDocument):
            doc = method.document
            rec.payload = {"filename": getattr(doc, "filename", None),
                           "path": str(getattr(doc, "path", "")), "caption": method.caption}
            rec.text = method.caption
            rec.message_id = next(self._ids)
            return self._msg(chat_id, rec.message_id, document=Document(
                file_id="FAKE", file_unique_id="FAKE", file_name=rec.payload["filename"]))
        if isinstance(method, SendInvoice):
            rec.payload = method.model_dump(exclude_none=True)
            rec.text = method.title
            rec.message_id = next(self._ids)
            return self._msg(chat_id, rec.message_id)
        rec.payload = method.model_dump(exclude_none=True)
        return True

    def calls(self, method: str) -> list[Sent]:
        return [c for c in self.log if c.method == method]

    def last(self, method: str | None = None) -> Sent:
        return [c for c in self.log if method is None or c.method == method][-1]


_ids = itertools.count(1)


def tg_user(uid: int, first_name: str = "Alex", lang: str = "en") -> User:
    return User(id=uid, is_bot=False, first_name=first_name, language_code=lang)


def text_update(u: User, text: str) -> Update:
    ents = ([{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
            if text.startswith("/") else None)
    return Update(update_id=next(_ids), message=Message(
        message_id=next(_ids), date=int(time.time()), chat=Chat(id=u.id, type="private"),
        from_user=u, text=text, entities=ents))


def callback_update(u: User, data: str, message_id: int = 1) -> Update:
    msg = Message(message_id=message_id, date=int(time.time()), chat=Chat(id=u.id, type="private"),
                  from_user=BOT_USER, text=".")
    return Update(update_id=next(_ids), callback_query=CallbackQuery(
        id=str(next(_ids)), from_user=u, chat_instance="ci", message=msg, data=data))


def pre_checkout_update(u: User, payload: str, total: int, currency: str = "XTR") -> Update:
    return Update(update_id=next(_ids), pre_checkout_query=PreCheckoutQuery(
        id=f"pcq{next(_ids)}", from_user=u, currency=currency, total_amount=total,
        invoice_payload=payload))


def payment_update(u: User, payload: str, total: int, charge_id: str | None = None) -> Update:
    sp = SuccessfulPayment(currency="XTR", total_amount=total, invoice_payload=payload,
                           telegram_payment_charge_id=charge_id or f"stxFAKE{next(_ids):06d}",
                           provider_payment_charge_id="")
    return Update(update_id=next(_ids), message=Message(
        message_id=next(_ids), date=int(time.time()), chat=Chat(id=u.id, type="private"),
        from_user=u, successful_payment=sp))


class Harness:
    """A bot + dispatcher wired to FakeSession. `await h.send(user, '/start ig_reel_12')`."""

    def __init__(self, app: App) -> None:
        self.app = app
        self.session = FakeSession()
        self.bot = Bot("123456:TEST-TOKEN-NOT-REAL", session=self.session, default=default_props())
        self.dp: Dispatcher = build_dispatcher(app)

    async def feed(self, update: Update) -> None:
        await self.dp.feed_update(self.bot, update)

    async def send(self, u: User, text: str) -> None:
        await self.feed(text_update(u, text))

    async def tap(self, u: User, data: str) -> None:
        await self.feed(callback_update(u, data))

    async def pay_stars(self, u: User, charge_id: str | None = None,
                        total: int | None = None) -> bool:
        """Play Telegram's side of a Stars payment: pre-checkout, then successful_payment.
        Returns False if the bot rejected the pre-checkout (no payment happens then)."""
        inv = self.session.last("SendInvoice").payload
        amount = total if total is not None else inv["prices"][0]["amount"]
        await self.feed(pre_checkout_update(u, inv["payload"], amount))
        if not self.session.last("AnswerPreCheckoutQuery").payload["ok"]:
            return False
        await self.feed(payment_update(u, inv["payload"], amount, charge_id))
        return True
