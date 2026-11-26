# Telegram Funnel Analytics

A Telegram bot that sells a digital product and shows **which post brought the money**. Every link in Instagram, TikTok or YouTube carries its own tag. The bot remembers the tag, tracks each step of the funnel, takes payment in **Telegram Stars**, and writes everything to SQLite and **Google Sheets**. `python report.py` prints source → starts → buyers → revenue.

Python 3.10+, aiogram 3. Everything below runs **without a Telegram token**: the tests and the demo drive the real handlers through a fake Telegram.

![demo](docs/demo.gif)

*Rendered by [`tools/make_demo_gif.py`](tools/make_demo_gif.py) from a real run of the handlers. Left: the chat as the bot produced it. Right: the events stored after each step. Last frame: the report on demo data.*

## Problem

You post Reels, TikToks and Shorts that all point to one bot. Sales come in, but you can't tell which post or bio link produced them, so you can't tell what to post more of. Telegram shows no traffic sources, and link shorteners stop counting at the click: they never see who paid.

## Solution

- **Tagged deep links.** `t.me/your_bot?start=ig_reel_12`: Telegram passes `ig_reel_12` to the bot with `/start`. `make_links.py` generates one link per post and rejects tags Telegram would break (64 chars max, only `a-z 0-9 _ -`).
- **First and last touch.** The first tag that brought a user is kept forever. If they come back later from another post, that tag is stored as the last touch. Reopening the bot from the chat list (a bare `/start`) is not counted as a new touch.
- **Funnel events.** `start` → `language` → `free_open` → `file_download` → `checkout` → `purchase` (plus `refund`, `paysupport`). Each event stores the user's first-touch and current source.
- **Stars payment.** A native invoice in `XTR`. The pre-checkout step checks price, payload and owner. A payment re-delivered by Telegram is counted once (key: `telegram_payment_charge_id`). A buyer who taps "Buy" again gets the file again, not a second invoice. `/refund <charge_id>` for the admin, `/paysupport` for users.
- **Google Sheets without the Sheets API.** A small [`apps_script.gs`](apps_script.gs) web app receives batches of events, rejects bad ones, drops duplicates, and rebuilds a `Summary` tab every 15 minutes. No Google Cloud project and no service account.
- **Nothing is lost when Google is down.** SQLite is the source of truth and the outbox. Events reach Sheets in the background. A failed push backs off (15 s up to 5 min) instead of hitting Google on every click, and is retried by a loop every 30 s. A batch the script refuses as invalid is parked in SQLite, so it can't block the events behind it. The bot never waits for Google.
- **Report.** `report.py`: by source or by platform, first- or last-touch, date range, CSV and a standalone HTML page. Admins can also send `/stats` in the bot.

```mermaid
flowchart LR
    subgraph social["Social media"]
        R["Instagram Reel<br/>comment 'BOOK'"] --> MC["ManyChat DM<br/>button with link"]
        T["TikTok / YouTube<br/>bio, description"]
    end
    MC --> L["t.me/your_bot?start=ig_reel_12"]
    T --> L2["t.me/your_bot?start=yt_desc"]
    L --> B
    L2 --> B
    subgraph bot["Telegram bot (aiogram 3)"]
        B["/start + tag<br/>first & last touch"] --> F["language → free chapter<br/>→ PDF → checkout"]
        F --> P["Stars invoice (XTR)<br/>pre-checkout check"]
        P --> D["successful_payment<br/>deliver PDF, once per charge"]
    end
    B -. events .-> DB[("SQLite<br/>events + outbox")]
    F -. events .-> DB
    D -. events .-> DB
    DB -- "batches of 100,<br/>retry every 30 s" --> GAS["Apps Script web app<br/>secret check, dedupe"]
    GAS --> GS["Google Sheet<br/>Events + Summary"]
    DB --> REP["report.py<br/>source → starts → buyers → revenue"]
```

## Report on demo data

![report](docs/report.png)

```
$ python demo/simulate.py         # ~2 500 simulated users through the real handlers, ~10 s
$ python report.py --db data/demo.db
Funnel by source (first-touch), 2026-11-08 .. 2026-11-25
Source           Starts  Lang  Free   PDF  Checkout  Buyers   Conv  Refunds   Stars    ~USD
-------------------------------------------------------------------------------------------
ig_reel_12          520   501   352   322       108      45   8.7%        2  10 750  139.75
yt_desc             240   237   177   158        71      33  13.8%        0   8 250  107.25
tg_channel_post     150   148   117   105        63      31  20.7%        0   7 750  100.75
ig_bio              180   175   109    89        37      18  10.0%        0   4 500   58.50
ig_reel_07          290   280   158   132        36      14   4.8%        0   3 500   45.50
yt_shorts_04        210   199   110    88        30      13   6.2%        0   3 250   42.25
direct              110   108    62    47        22       9   8.2%        0   2 250   29.25
tt_video_31         480   438   204   144        23       5   1.0%        0   1 250   16.25
tt_bio              310   286   142   102        15       2   0.6%        0     500    6.50
invalid              12    11     4     3         3       0   0.0%        0       0    0.00
-------------------------------------------------------------------------------------------
TOTAL              2502  2383  1435  1190       408     170   6.8%        2  42 000  546.00
```

The traffic and conversion rates in the simulator are invented for the demo. What the table shows is the kind of answer you get: here TikTok brings a third of the users but only about 4% of the revenue, and the Telegram channel post converts best.

*Buyers* counts everyone who paid, including refunded buyers; *Stars* is net of refunds. In the last-touch view a refund is credited to the same source as its sale.

Other views: `--by platform`, `--model last`, `--since 2026-11-20`, `--csv report.csv`, `--html report.html`.

## Run it in 5 minutes

```bash
git clone <this repo> && cd tg-funnel-analytics
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q                  # 75 tests, ~1 s, no network
python demo/simulate.py              # demo data -> data/demo.db
python report.py --db data/demo.db --html report.html
```

With a real bot:

1. Create a bot in [@BotFather](https://t.me/BotFather), copy the token.
2. `cp .env.example .env`, set `BOT_TOKEN`, `BOT_USERNAME`, your Telegram id in `ADMIN_IDS`. Keep `PAYMENT_MODE=demo` for the first test.
3. `python run_bot.py`
4. `python make_links.py --bot your_bot --from campaigns.example.txt --out links.csv`, open one of the links, go through the funnel, then `python report.py`.
5. Switch to `PAYMENT_MODE=stars` when you're ready. To test real Stars payments without spending, connect the bot to Telegram's test environment (see [Telegram Stars docs](https://core.telegram.org/bots/payments-stars)).

Replace `assets/sample-chapter.pdf` and `assets/full-book.pdf` with your files and edit the texts in `funnel/texts.py` (English and Ukrainian included).

## Connect Google Sheets

1. Create a Google Sheet → **Extensions → Apps Script** → paste [`apps_script.gs`](apps_script.gs) → Save.
2. **Project Settings → Script properties** → add `SECRET` with a long random value.
3. Run `setup` once (creates the `Events` and `Summary` tabs), then `installTrigger` (Summary every 15 min).
4. **Deploy → New deployment → Web app**, execute as *Me*, access *Anyone*. Put the `/exec` URL into `SHEETS_WEBHOOK_URL` and the secret into `SHEETS_SECRET`.
5. Restart the bot. Opening the `/exec` URL in a browser shows `{"ok":true,"events":N}`.

Details that matter:

- **The secret is in the JSON body, not in a header**, because Apps Script's `doPost(e)` can't read request headers.
- **Apps Script answers POST with a 302 redirect** to `script.googleusercontent.com`. The client follows it as GET (like `curl -L`) to read the result. A test reproduces this on a local server.
- **Retries can't create duplicate rows.** Every event has an `event_id`; the script checks its cache and then the last 5 000 rows before appending.
- **Personal data.** By default the sheet gets a salted hash instead of the Telegram user id (`HASH_USER_IDS=1`). Usernames and names are never stored.

## Instagram comments and ManyChat

The usual setup is "comment a keyword under a Reel, get a link in DMs". Give **every Reel its own tag**, and the report shows revenue per Reel:

1. `python make_links.py --bot your_bot ig_reel_12` → `https://t.me/your_bot?start=ig_reel_12`.
2. ManyChat → **Automation → Instagram → "User comments on your Post or Reel"** → pick the Reel → keyword `BOOK`.
3. Action: **Send Message** with a button *"Get the free chapter"* → URL = the link from step 1. Optionally a public reply to the comment.
4. Repeat for each Reel with a new tag (`ig_reel_13` …). For the bio, Stories link stickers and Highlights, use `ig_bio`, `ig_story_…` and so on.

Optional, to see the step **before** Telegram: add a ManyChat **External Request** action (a ManyChat Pro feature) that POSTs to the same Apps Script URL:

```json
{"secret": "<SHEETS_SECRET>",
 "events": [{"event_id": "mc-<Contact Id>-ig_reel_12", "user": "mc_<Contact Id>",
             "event": "ig_dm_sent", "source": "ig_reel_12"}]}
```

The `event_id` built from the contact and the Reel means the same person is counted once per Reel. A missing `ts` is filled with the server time. The `Summary` tab then has an `ig_dm_sent` column next to `start`, so you see *comment DMs sent → bot starts → buyers* per Reel.

Prefer no ManyChat? The same comment → DM flow can run on the Instagram Graph API directly, see [instagram-dm-autoreply-bot](https://github.com/DanyloSkrypka/instagram-dm-autoreply-bot).

## Why payment is in Telegram Stars

Telegram's rule for bots: **"Payments for digital goods and services must be carried out exclusively in Telegram Stars"** ([Bot Payments API for Digital Products](https://core.telegram.org/bots/payments-stars)). The reason is Apple's and Google's app store rules: if a bot sells digital goods through other currencies or card providers, Telegram may not show it to mobile users. An e-book, a course or a PDF is a digital product, so:

- the invoice uses currency `XTR` and an empty `provider_token`, no payment provider needed;
- the bot answers `/paysupport` (also required by Telegram);
- refunds go through `refundStarPayment`, here `/refund <charge_id>`;
- card providers (Stripe and others) remain an option for **physical** goods only.

The report's `~USD` column multiplies Stars by `STAR_USD` (default `0.013`, an approximate payout value per Star). Telegram sets this value, so check the current rate and set your own.

## Tests

`python -m pytest -q`: **75 tests, about 1 s, no network.**

- `test_funnel.py`: the real aiogram handlers through a fake Bot API session. Full Stars flow, first vs last touch, a bare `/start` not overwriting a tag, broken tags, duplicate `successful_payment`, a forwarded invoice, a price change, double tap on the demo pay button, the demo button ignored in Stars mode, refunds (admin only, once, credited to the sale's source, Telegram refusing a refund), a blocked bot during delivery not losing the purchase, `/stats`.
- `test_tracker.py`: a fake Apps Script webhook. Hashed ids, Sheets down → events wait in SQLite → retried, backoff while it's down, an invalid batch parked, wrong secret, a lost response doesn't duplicate rows, a 250-event backlog sent as 100/100/50, CSV header written once, the 302 → GET redirect on a local aiohttp server.
- `test_apps_script.py`: runs `apps_script.gs` in Node.js with mocked Google services (`tools/gas_harness.js`). Bad secret and JSON, dedupe after cache expiry, a bad event rejects the batch, a 201-event batch (the cache takes 100 keys per call), Summary sorted by revenue with the `ig_dm_sent` column, ManyChat-style events, and a **contract test**: the exact JSON the bot sends goes through `doPost`, and the script's `Summary` must match `report.py`. Skipped if Node is not installed.
- `test_report.py`, `test_sources.py`, `test_config.py`: numbers, attribution models, filters, HTML escaping, both CLIs, tag rules.

## Project layout

```
funnel/
  bot.py          aiogram handlers: /start + tag, language, free chapter, PDF, Stars, refund, /stats
  sources.py      tag parsing and validation, platform names, link builder
  store.py        SQLite: users (first/last touch), events (also the Sheets outbox), purchases
  tracker.py      track() -> SQLite + CSV; background push to Apps Script with retries
  report.py       aggregation + text / CSV / HTML / Telegram output
  texts.py        bot texts (EN, UK)
  testing.py      fake Telegram used by tests and the demo
apps_script.gs    Google Sheets receiver (paste into Apps Script)
run_bot.py        start the bot (long polling)
make_links.py     tagged links for posts
report.py         report CLI
demo/simulate.py  demo data through the real handlers
tools/            demo PDFs, demo GIF, Node harness for apps_script.gs
```

## License

MIT, see [LICENSE](LICENSE).
