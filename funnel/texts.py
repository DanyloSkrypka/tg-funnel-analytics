"""Bot texts. The demo product is a fictional e-book; swap the strings for your product."""

LANGS = {"en": "English", "uk": "Українська"}

T = {
    "en": {
        "choose_lang": "Hi! Choose your language:",
        "menu": ("<b>Focus in 30 Days</b> — a short practical e-book: one small habit a day, "
                 "no fluff.\n\nRead the first chapter for free, then decide."),
        "btn_free": "Read the free chapter",
        "btn_buy": "Buy the e-book — {price} ⭐",
        "free": ("<b>Chapter 1. The 2-minute start</b>\n\n"
                 "Most plans fail on day one because the first step is too big. "
                 "Pick a task you can start in two minutes and stop there...\n\n"
                 "The full chapter is in the PDF below."),
        "btn_file": "Download the chapter (PDF)",
        "file_caption": "Chapter 1 — free sample",
        "after_file": "Liked it? The full book has 30 chapters and a printable tracker.",
        "invoice_title": "Focus in 30 Days (e-book)",
        "invoice_desc": "PDF, 30 chapters + habit tracker. Delivered here right after payment.",
        "invoice_label": "E-book",
        "demo_invoice": ("<b>Demo checkout</b>\nIn production this is a native Telegram Stars "
                         "invoice. Here the button simulates a successful payment."),
        "btn_demo_pay": "Pay {price} ⭐ (demo)",
        "paid": "Thank you! Here is your book. It stays in this chat, you can download it any time.",
        "book_caption": "Focus in 30 Days — full version",
        "already": "You already own the book, here it is again:",
        "paysupport": ("Payment problems or a refund request? Write to {contact} "
                       "and include the date of payment. We answer within 24 hours."),
    },
    "uk": {
        "choose_lang": "Привіт! Обери мову:",
        "menu": ("<b>Фокус за 30 днів</b> — коротка практична е-книга: одна маленька звичка "
                 "на день, без води.\n\nПрочитай перший розділ безкоштовно, а потім вирішуй."),
        "btn_free": "Безкоштовний розділ",
        "btn_buy": "Купити е-книгу — {price} ⭐",
        "free": ("<b>Розділ 1. Старт за 2 хвилини</b>\n\n"
                 "Більшість планів ламається в перший день, бо перший крок завеликий. "
                 "Обери справу, яку можна почати за дві хвилини, і зупинись...\n\n"
                 "Повний розділ — у PDF нижче."),
        "btn_file": "Завантажити розділ (PDF)",
        "file_caption": "Розділ 1 — безкоштовно",
        "after_file": "Сподобалось? У повній книзі 30 розділів і трекер для друку.",
        "invoice_title": "Фокус за 30 днів (е-книга)",
        "invoice_desc": "PDF, 30 розділів + трекер звичок. Прийде сюди одразу після оплати.",
        "invoice_label": "Е-книга",
        "demo_invoice": ("<b>Демо-оплата</b>\nУ робочій версії тут рахунок Telegram Stars. "
                         "Кнопка імітує успішну оплату."),
        "btn_demo_pay": "Оплатити {price} ⭐ (демо)",
        "paid": "Дякуємо! Ось твоя книга. Вона лишається в цьому чаті.",
        "book_caption": "Фокус за 30 днів — повна версія",
        "already": "Книга вже твоя, ось вона ще раз:",
        "paysupport": ("Проблема з оплатою чи повернення? Напиши {contact} і вкажи дату "
                       "оплати. Відповідаємо протягом 24 годин."),
    },
}


def t(lang: str | None, key: str, **kw) -> str:
    s = T.get(lang or "en", T["en"]).get(key) or T["en"][key]
    return s.format(**kw) if kw else s
