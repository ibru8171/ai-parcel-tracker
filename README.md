# 📦 Parcel Tracker

> Paste a tracking number, a list, or the whole SMS or e-mail it came in: see which courier has it, where it is, whether something is wrong, and exactly what to do next, in your own language.

[![tests](https://github.com/ibru8171/ai-parcel-tracker/actions/workflows/tests.yml/badge.svg)](https://github.com/ibru8171/ai-parcel-tracker/actions/workflows/tests.yml) ![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![Streamlit](https://img.shields.io/badge/UI-Streamlit-red) ![Claude](https://img.shields.io/badge/LLM-Claude-orange) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

![📦 Parcel Tracker screenshot](docs/screenshot.png)

## The problem it solves

Online orders now arrive through a dozen different couriers: India Post, Delhivery, Ekart, Blue Dart,
DTDC, Xpressbees, Amazon, and UPS, FedEx, DHL or a foreign post for anything from abroad. The tracking
number comes buried in an SMS between an order id, an OTP and a helpline number, and every courier has
its own website and its own jargon ("RTO", "NDR", "held at FPO", "bagged", "manifested").

People mostly need three answers: **which courier is this, where is my parcel, and do I need to do
anything?** The moments that matter are easy to miss: a failed delivery attempt that turns into a
return after three tries, a parcel held at customs waiting for duty (and the scam SMS asking you to pay
it to a personal UPI ID), or a parcel that silently stopped moving a week ago.

This app takes whatever you paste, finds the tracking numbers in it, works out the courier (with
check-digit validation where couriers publish one), opens the official tracking page, and with a
17TRACK key shows live events from 3,000+ carriers in one timeline. Rules then flag what needs
attention and say what to do. Claude can explain it all in Hindi, Malayalam, Tamil or any other
language, and draft a polite message to the seller or the courier.

## Features

- **Paste anything**: one number, a list, or a whole SMS, e-mail or order page. The app finds the tracking
  numbers, including ones written in groups (`EE 123 456 785 IN`, `1Z 999 AA1 01 2345 6784`). It skips
  phone numbers, OTPs, order ids (Amazon `402-…`, Flipkart `OD…`), PIN codes, dates and amounts.
- **Carrier detection with check digits** where a published rule exists:
  - **UPU S10** postal numbers (India Post, Royal Mail and every other post): mod-11 check digit, plus the
    country it was posted in and the service (Speed Post / EMS, registered, parcel...)
  - **UPS** `1Z`, **FedEx** 12 and 15 digit, **USPS** 20-22 digit (including ZIP-prefixed barcode scans),
    **DHL Express** 10 digit (mod 7)
  - A wrong check digit is reported as a likely typo instead of being sent off as-is.
- **Indian couriers by format**: Delhivery, Blue Dart, DTDC, Ekart, Ecom Express, Xpressbees, Shadowfax
  and Amazon. They publish no check digit, so these are labelled *format match only*. When several
  couriers fit, all are shown with confidence and reasons, and you pick.
- **Official tracking links** for every carrier (with the number filled in where the carrier supports it),
  plus the universal 17TRACK page. No key needed.
- **Live status through the 17TRACK API (v2.4)**, optional: numbers are registered automatically.
  Registration is asynchronous, so a brand-new number says *check again in a minute*. Quota, daily-limit,
  invalid-number, unknown-carrier, rate-limit and network errors each get a plain explanation. The key is
  read from `SEVENTEENTRACK_API_KEY`, Streamlit secrets or a password box, and is never stored or logged.
- **One status language**: every provider's events are mapped to seven statuses (info received, in
  transit, out for delivery, delivered, needs attention, returned, unknown) and shown in your time zone.
- **Insights with next steps**:
  - days in transit and the age of the last scan
  - a **stalled** alert (3 days without a scan in-country, 7 days internationally)
  - customs holds, with a warning about duty-payment scams
  - failed delivery attempts and address problems, and returns to the seller
  - labels created but never picked up
  - a delivery window: the carrier's own estimate, or a rough range labelled as an estimate, or
    "later than usual"
- **Plain-language summary and "what to do now"** in any language with Claude, or from built-in templates
  in English, Hindi and Malayalam.
- **Draft a message to the seller or the courier** that quotes the tracking number and the dated events
  and asks for one concrete action. Placeholders such as `[Order number]` are used instead of invented
  details.
- **Watchlist** (SQLite): nicknames, *Refresh all* with changes since the last check highlighted
  (`In transit → Out for delivery`), status overview, timeline per parcel, remove, CSV export.
- **Eight demo parcels** (fictional, format-valid numbers made of zeros). They cover delivered, out for
  delivery, in transit, a customs hold, a failed attempt, a stalled parcel, a return and a label-only
  shipment. They never leave the app.

## How it works

```
 pasted text ──► extract_ids: grouped-number patterns + tokens
                  − phones, OTPs, order ids, PIN codes, amounts, dates (keyword context + shapes)
        │
        ▼
 detect: check-digit validators (S10 mod 11, UPS, FedEx, USPS mod 10, DHL mod 7)
         + format rules for couriers without check digits → ranked candidates, "please confirm" if close
        │
        ├──► official tracking link (deep link or landing page) + 17TRACK universal link
        │
        ▼
 tracker: demo numbers → DemoProvider (never sent anywhere)
          others      → 17TRACK v2.4: /gettrackinfo → not registered? /register → "check again"
                        (or "link only" when no key is set)
        │
        ▼
 normalize → 7 statuses, UTC → your time zone
        │
        ▼
 insights: transit days, last-scan age, stalled / customs / failed / returned / not picked up,
           ETA (carrier window, else typical-transit range labelled as an estimate)
        │
        ├──► summary + "what to do now"  (Claude in any language, or EN / HI / ML templates)
        ├──► message to seller / courier (Claude, or English template with [placeholders])
        └──► watchlist (SQLite): snapshot, change detection, CSV
```

**17TRACK in short** (from the official v2.4 docs): every call is a `POST` to
`https://api.17track.net/track/v2.4/<endpoint>` with the header `17token: <key>`. A number must be
registered before `/gettrackinfo` returns data. First results usually arrive within seconds,
sometimes minutes. Each registration uses quota (USPS 5, Royal Mail 2). At most 40 numbers per call and 3
calls per second; the client batches and paces itself. To try it, create an account at
[api.17track.net](https://api.17track.net) (new accounts get a one-time free allocation) and paste the
key into the sidebar, or run:

```bash
export SEVENTEENTRACK_API_KEY=...     # or put it in .streamlit/secrets.toml
streamlit run app.py
```

**Adding another tracking service** (for example AfterShip): write a class with a `name` and a
`track(requests) -> {number: Tracking}` method (see `parceltrack/providers/base.py`) and pass it to
`tracker.track`.

## Quick start

```bash
git clone https://github.com/ibru8171/ai-parcel-tracker.git
cd ai-parcel-tracker
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

The app opens at http://localhost:8501. **It works without any API key**: the machine-learning
and rule-based parts run fully offline.

### Turn on the Claude features (optional)

With Claude enabled, the status summary and the "what to do now" list are written in the reader's chosen language (Hindi, Malayalam, Tamil, Bengali, Arabic, Spanish and more). Claude also drafts the message to the seller or courier in any language. Claude receives only the tracking events and the rule-based insights, and is told never to invent dates, places, phone numbers, websites or amounts, and to use placeholders for missing details. Without Claude, built-in templates write the summary in English, Hindi and Malayalam and the message in English.

Sign in once with the Anthropic CLI (`ant auth login`), **or** set an API key from
https://console.anthropic.com:

```bash
# macOS/Linux
export ANTHROPIC_API_KEY=sk-ant-...
# Windows PowerShell
$env:ANTHROPIC_API_KEY = "sk-ant-..."
```

| Variable | Default | Purpose |
|---|---|---|
| `CLAUDE_MODEL` | `claude-opus-5-5` | Claude model to use |
| `CLAUDE_EFFORT` | `medium` | Reasoning effort: `low`, `medium`, `high`, `xhigh`, `max` |
| `AI_OFFLINE` | unset | Set to `1` to force offline mode |

If Claude declines a request, the API retries it automatically on a fallback model (server-side
fallback). If Claude is unreachable, the app falls back to its built-in logic, so it never breaks.

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest
```

## Project structure

```
parceltrack/
  detect.py       find numbers in text; check-digit validators; carrier candidates and confidence
  carriers.py     carriers, 17TRACK carrier codes, official tracking links
  providers/
    base.py       provider interface (add AfterShip or others here)
    seventeen.py  17TRACK API v2.4 client: register / gettrackinfo / getquota, error codes, batching
    demo.py       eight fictional demo parcels and a demo SMS
  tracker.py      routes demo numbers to the demo provider, others to the live provider
  normalize.py    17TRACK statuses → 7 app statuses; time zones
  insights.py     transit time, stalled, customs, failed attempt, return, ETA
  explain.py      summary + message (Claude or templates: EN / HI / ML)
  store.py        SQLite watchlist with change detection
  models.py       Event / Tracking
  llm.py          Claude helper with offline fallback
tests/            check digits, extraction, detection, 17TRACK client (mocked HTTP), insights, watchlist,
                  templates, Claude path with a fake client
app.py            Streamlit app
```

## Limitations

- **Courier detection is a guess for couriers without check digits.** Delhivery, Xpressbees, Blue Dart,
  Ecom Express and others use plain numbers of overlapping lengths, so a 13-digit number may belong to
  several of them. The app shows all candidates and asks you to confirm. The UPU, UPS, FedEx, USPS and
  DHL check digits are strong evidence, but some FedEx and DHL services use other formats.
- **Live status depends on 17TRACK**: its carrier coverage, how often it refreshes (every 6-12 hours after
  the first result), and your quota. A brand-new number may show nothing for a few minutes. Some carriers
  need extra details (postal code, phone digits) that this app does not ask for yet.
- **No scraping by design.** Without a 17TRACK key the app does not fetch carrier websites; it gives you
  the official link instead. Links marked "paste the number" open the courier's tracking page, where you
  enter the number yourself.
- The delivery window shown as an *estimate* comes from rule-of-thumb transit times, not measured data.
  The carrier's own estimate is used whenever 17TRACK provides one.
- The 17TRACK client was written from the official v2.4 documentation and tested against mocked responses
  in the documented shapes. Only the invalid-key reply was checked against the live API; a full live run
  with a real key has not been done in this repository's tests.
- Carrier event descriptions are shown as the carrier wrote them (usually English); offline templates
  translate only the summary and the advice.
- Demo parcels, the demo SMS, names and phone numbers are fictional.

## License

MIT. See [LICENSE](LICENSE).
