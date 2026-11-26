"""The real aiogram handlers, driven through a fake Telegram (no network, no token)."""
from conftest import ADMIN, make_harness

from funnel.testing import tg_user


def events(h, user_id=None):
    q = "SELECT event, source, touch_source, value FROM events"
    rows = h.app.store.db.execute(q + (" WHERE user_id=?" if user_id else "") + " ORDER BY rowid",
                                  (user_id,) if user_id else ()).fetchall()
    return [tuple(r) for r in rows]


async def full_flow(h, u, tag="ig_reel_12"):
    await h.send(u, f"/start {tag}")
    await h.tap(u, "lang:en")
    await h.tap(u, "free")
    await h.tap(u, "file")
    await h.tap(u, "buy")


async def test_full_stars_flow_records_every_step(h):
    u = tg_user(1)
    await full_flow(h, u)
    inv = h.session.last("SendInvoice").payload
    assert inv["currency"] == "XTR" and inv["provider_token"] == ""
    assert inv["prices"] == [{"label": "E-book", "amount": 250}]
    assert await h.pay_stars(u, charge_id="stx1")
    assert [e[0] for e in events(h)] == ["start", "language", "free_open", "file_download",
                                         "checkout", "purchase"]
    assert all(e[1] == "ig_reel_12" for e in events(h))
    assert events(h)[-1][3] == 250
    docs = h.session.calls("SendDocument")
    assert [d.payload["filename"] for d in docs] == ["chapter-1-sample.pdf", "focus-in-30-days.pdf"]
    assert h.app.store.owns(1, "ebook_v1")


async def test_first_touch_kept_last_touch_updated(h):
    u = tg_user(2)
    await h.send(u, "/start tt_bio")
    await h.tap(u, "lang:uk")
    await h.send(u, "/start yt_desc")          # came back from another post
    await h.send(u, "/start")                  # reopened from chat list: not a new touch
    await h.tap(u, "buy")
    user = h.app.store.get_user(2)
    assert (user.first_source, user.last_source, user.lang) == ("tt_bio", "yt_desc", "uk")
    assert events(h, 2)[-1] == ("checkout", "tt_bio", "yt_desc", 0)
    # Known user + language set: second /start goes straight to the menu, in Ukrainian.
    assert "Фокус за 30 днів" in h.session.calls("SendMessage")[-1].text


async def test_start_without_tag_and_with_broken_tag(h):
    await h.send(tg_user(3), "/start")
    await h.send(tg_user(4), "/start ig reel%2012")
    assert h.app.store.get_user(3).first_source == "direct"
    assert h.app.store.get_user(4).first_source == "invalid"


async def test_language_prompt_is_bilingual(h):
    await h.send(tg_user(5), "/start yt_desc")
    msg = h.session.last("SendMessage")
    assert "Choose your language" in msg.text and "Обери мову" in msg.text
    assert msg.buttons == [[("English", "lang:en"), ("Українська", "lang:uk")]]


async def test_unknown_language_is_ignored(h):
    u = tg_user(6)
    await h.send(u, "/start yt_desc")
    await h.tap(u, "lang:xx")
    assert h.app.store.get_user(6).lang is None
    assert [e[0] for e in events(h, 6)] == ["start"]


async def test_duplicate_payment_update_counted_once(h):
    u = tg_user(7)
    await full_flow(h, u)
    assert await h.pay_stars(u, charge_id="stxSAME")
    # Telegram re-delivers the same successful_payment (e.g. after a bot restart).
    from funnel.testing import payment_update
    await h.feed(payment_update(u, "ebook_v1:7", 250, charge_id="stxSAME"))
    assert [e[0] for e in events(h, 7)].count("purchase") == 1


async def test_owner_gets_book_again_without_new_invoice(h):
    u = tg_user(8)
    await full_flow(h, u)
    await h.pay_stars(u, charge_id="stx8")
    invoices = len(h.session.calls("SendInvoice"))
    await h.tap(u, "buy")
    assert len(h.session.calls("SendInvoice")) == invoices
    assert h.session.last("SendDocument").payload["filename"] == "focus-in-30-days.pdf"
    assert [e[0] for e in events(h, 8)].count("checkout") == 1


async def test_pre_checkout_rejects_wrong_amount(h):
    u = tg_user(9)
    await full_flow(h, u)
    assert not await h.pay_stars(u, total=1)
    ans = h.session.last("AnswerPreCheckoutQuery").payload
    assert ans["ok"] is False and "outdated" in ans["error_message"]
    assert "purchase" not in [e[0] for e in events(h, 9)]


async def test_pre_checkout_rejects_someone_elses_invoice(h):
    from funnel.testing import pre_checkout_update
    a, b = tg_user(10), tg_user(11)
    await full_flow(h, a)
    await h.send(b, "/start tt_bio")
    await h.feed(pre_checkout_update(b, "ebook_v1:10", 250))   # forwarded invoice
    assert h.session.last("AnswerPreCheckoutQuery").payload["ok"] is False


async def test_price_change_invalidates_old_invoices():
    h = make_harness("stars", price=300)
    from funnel.testing import pre_checkout_update
    u = tg_user(12)
    await h.send(u, "/start yt_desc")
    await h.feed(pre_checkout_update(u, "ebook_v1:12", 250))   # invoice sent before the price change
    assert h.session.last("AnswerPreCheckoutQuery").payload["ok"] is False


async def test_demo_mode_fake_pay_button(h_demo):
    u = tg_user(13)
    await full_flow(h_demo, u, tag="tg_channel_post")
    assert not h_demo.session.calls("SendInvoice")
    assert h_demo.session.last("SendMessage").buttons == [[("Pay 250 ⭐ (demo)", "demo_pay")]]
    await h_demo.tap(u, "demo_pay")
    await h_demo.tap(u, "demo_pay")                 # double tap: still one purchase
    ev = [e[0] for e in events(h_demo, 13)]
    assert ev.count("purchase") == 1
    assert h_demo.app.store.db.execute("SELECT charge_id FROM purchases").fetchone()[0].startswith("demo-")


async def test_demo_pay_ignored_in_stars_mode(h):
    u = tg_user(14)
    await full_flow(h, u)
    await h.tap(u, "demo_pay")
    assert "purchase" not in [e[0] for e in events(h, 14)]
    assert not h.app.store.owns(14, "ebook_v1")


async def test_callback_from_unknown_user_is_still_counted(h):
    await h.tap(tg_user(15), "free")                 # e.g. DB was reset, old message tapped
    assert events(h, 15) == [("free_open", "direct", "direct", 0)]


async def test_paysupport(h):
    await h.send(tg_user(16), "/paysupport")
    assert "@demo_support" in h.session.last("SendMessage").text
    assert events(h, 16)[-1][0] == "paysupport"


async def test_refund_admin_only_and_net_revenue(h):
    from funnel import report
    u = tg_user(17)
    await full_flow(h, u)
    await h.pay_stars(u, charge_id="stx17")
    await h.send(tg_user(18), "/refund stx17")                 # not an admin: silently ignored
    assert not h.session.calls("RefundStarPayment")
    await h.send(tg_user(ADMIN), "/refund stx17")
    call = h.session.last("RefundStarPayment").payload
    assert call == {"user_id": 17, "telegram_payment_charge_id": "stx17"}
    assert not h.app.store.owns(17, "ebook_v1")
    await h.send(tg_user(ADMIN), "/refund stx17")              # second time: refused
    assert len(h.session.calls("RefundStarPayment")) == 1
    rows, total = report.build(h.app.store)
    assert (total.purchases, total.refunds, total.revenue) == (1, 1, 0)


async def test_stats_command_for_admin(h):
    for i, tag in enumerate(["ig_reel_12", "ig_reel_12", "tt_bio"]):
        u = tg_user(100 + i)
        await full_flow(h, u, tag)
        if tag == "ig_reel_12":
            await h.pay_stars(u, charge_id=f"stx{i}")
    await h.send(tg_user(18), "/stats")
    assert "Funnel by source" not in (h.session.last("SendMessage").text or "")
    await h.send(tg_user(ADMIN), "/stats")
    text = h.session.last("SendMessage").text
    assert "3 starts, 2 buyers, 500 ⭐" in text
    assert "<code>ig_reel_12</code>: 2 → 2 (100.0%), 500 ⭐" in text


async def test_broken_tag_does_not_overwrite_last_touch(h):
    u = tg_user(19)
    await h.send(u, "/start yt_desc")
    await h.send(u, "/start ig reel%2012")
    assert h.app.store.get_user(19).last_source == "yt_desc"


async def test_refund_credited_to_the_source_of_the_sale(h):
    from funnel import report
    u = tg_user(20)
    await full_flow(h, u, tag="tt_bio")
    await h.pay_stars(u, charge_id="stx20")
    await h.send(u, "/start yt_desc")                 # comes back later from another post
    await h.send(tg_user(ADMIN), "/refund stx20")
    rows, _ = report.build(h.app.store, model="last")
    r = {x.key: x for x in rows}
    assert (r["tt_bio"].revenue, r["tt_bio"].refunds) == (0, 1)
    assert r["yt_desc"].revenue == 0 and r["yt_desc"].refunds == 0


async def test_delivery_failure_keeps_the_purchase(h):
    u = tg_user(21)
    await full_flow(h, u)
    h.session.fail["SendDocument"] = "Forbidden: bot was blocked by the user"
    await h.pay_stars(u, charge_id="stx21")           # must not raise
    assert h.app.store.owns(21, "ebook_v1")
    assert [e[0] for e in events(h, 21)][-1] == "purchase"


async def test_refund_refused_by_telegram_is_reported(h):
    u = tg_user(22)
    await full_flow(h, u)
    await h.pay_stars(u, charge_id="stx22")
    h.session.fail["RefundStarPayment"] = "Bad Request: CHARGE_ALREADY_REFUNDED"
    await h.send(tg_user(ADMIN), "/refund stx22")
    assert "Telegram refused the refund" in h.session.last("SendMessage").text
    assert h.app.store.owns(22, "ebook_v1")           # not marked refunded locally
