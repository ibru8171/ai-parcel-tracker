"""Parcel Tracker: paste tracking numbers (or a whole SMS / e-mail) and see where every parcel is."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import streamlit as st

from parceltrack import CARRIERS, analyse, detect, extract_ids, is_ambiguous, track, universal_url
from parceltrack import models as m
from parceltrack.explain import LANGUAGES, letter, summary
from parceltrack.llm import llm_available
from parceltrack.normalize import ago, local, local_date, short_date
from parceltrack.providers import DEMO_TEXT, SeventeenTrack, is_demo
from parceltrack.store import Watchlist

ROOT = Path(__file__).resolve().parent
DB = os.getenv("PARCEL_DB", str(ROOT / "data" / "watchlist.db"))
TIMEZONES = ["Asia/Kolkata", "UTC", "Asia/Dubai", "Asia/Singapore", "Europe/London", "Europe/Berlin",
             "America/New_York", "America/Los_Angeles", "Australia/Sydney"]
LEVEL = {"info": st.info, "warning": st.warning, "error": st.error}

st.set_page_config(page_title="Parcel Tracker", page_icon="📦", layout="wide")
ss = st.session_state
ss.setdefault("found", [])          # list of numbers in the order found
ss.setdefault("cands", {})          # number -> candidates
ss.setdefault("carrier", {})        # number -> chosen carrier id ('' = not sure)
ss.setdefault("results", {})        # number -> Tracking
ss.setdefault("texts", {})          # cache of summaries / letters
ss.setdefault("searched", False)


@st.cache_resource
def watchlist() -> Watchlist:
    return Watchlist(DB)


def secret_key() -> str:
    key = os.getenv("SEVENTEENTRACK_API_KEY", "")
    if not key:
        try:
            key = st.secrets.get("SEVENTEENTRACK_API_KEY", "")
        except Exception:            # no secrets file
            key = ""
    return key


def carrier_label(cid: str) -> str:
    return CARRIERS[cid].name if cid in CARRIERS else "Not sure"


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.header("📦 Parcel Tracker")
    tz = st.selectbox("Time zone", TIMEZONES, key="tz")
    language = st.selectbox("Summary language", LANGUAGES, key="language")
    st.subheader("Live status")
    key = secret_key()
    if key:
        st.success("17TRACK key loaded from the server settings.")
    else:
        key = st.text_input("17TRACK API key (optional)", type="password", key="key17",
                            help="Get a key at api.17track.net. It is only kept for this browser session: it is "
                                 "never saved to disk, logged or shown.")
    live = SeventeenTrack(key) if key else None
    st.caption("With a key, numbers are registered with 17TRACK and live events are shown. Each new number uses "
               "1 unit of your 17TRACK quota (USPS 5, Royal Mail 2). Without a key you still get carrier "
               "detection and the official tracking links. Demo parcels never leave this app.")
    st.subheader("Claude")
    if llm_available():
        st.write("🟢 Claude writes the summaries and messages.")
    else:
        st.write("⚪ Offline: built-in templates (summary in English, Hindi, Malayalam; messages in English).")

st.title("📦 Parcel Tracker")
st.caption("Paste one tracking number, a list, or a whole SMS, e-mail or order page. The app finds the "
           "numbers, works out the carrier, shows where each parcel is and tells you what to do next.")

tab_track, tab_watch = st.tabs(["🔎 Track", f"⭐ Watchlist ({len(watchlist().numbers())})"])


def run_tracking(numbers: list[str]) -> None:
    with st.spinner("Checking..."):
        ss.results.update(track({n: ss.carrier.get(n, "") for n in numbers}, live=live))


def load_demo() -> None:
    ss.paste = DEMO_TEXT


def show_parcel(t: m.Tracking, now: datetime, prefix: str) -> None:
    """Status, alerts, summary, timeline and message drafting for one parcel."""
    if t.provider == "demo":
        st.caption("🧪 Demo parcel: fictional data, never sent to any tracking service.")
    if t.state == m.LINK_ONLY:
        st.info(t.message)
        return
    if t.state == m.PENDING:
        st.info(f"⏳ {t.message}")
        return
    if t.state == m.ERROR:
        st.error(t.message)
        return
    ins = analyse(t, now)
    c1, c2, c3, c4 = st.columns([1.5, 0.8, 0.8, 1.6])
    c1.metric("Status", f"{m.ICON[t.status]} {m.LABEL[t.status]}")
    c2.metric("Days in transit", f"{ins.days_in_transit:.1f}" if ins.days_in_transit is not None else "-")
    c3.metric("Last scan", ago(t.latest.time, now))
    if ins.delivered_at:
        c4.metric("Delivered", local_date(ins.delivered_at, tz))
    elif ins.eta.start and ins.eta.end:
        label = "Expected (carrier)" if ins.eta.source == "carrier" else "Expected (estimate)"
        same = local_date(ins.eta.start, tz) == local_date(ins.eta.end, tz)
        c4.metric(label, local_date(ins.eta.end, tz) if same else
                  f"{short_date(ins.eta.start, tz)} – {local_date(ins.eta.end, tz)}",
                  help=ins.eta.note)
    elif ins.eta.overdue_days:
        c4.metric("Expected", "Overdue", f"{ins.eta.overdue_days} day(s) late", delta_color="inverse",
                  help=ins.eta.note)
    else:
        c4.metric("Expected", "-", help=ins.eta.note or None)
    for a in ins.alerts:
        LEVEL[a.level](f"**{a.title}**\n\n" + "\n".join(f"- {s}" for s in a.steps))
    if t.carrier_tips:
        st.caption(f"Carrier notice: {t.carrier_tips}")

    left, right = st.columns([3, 2])
    with left:
        st.subheader("In plain words")
        ck = ("sum", t.number, language, tz, t.latest.time.isoformat() if t.latest else "")
        if ck not in ss.texts:
            with st.spinner("Writing the summary..."):
                ss.texts[ck] = summary(t, ins, language, tz)
        text, by = ss.texts[ck]
        st.markdown(text)
        st.caption(f"Written by {by}, only from the tracking events.")
        st.subheader("Ask for help")
        to = st.radio("Message to", ["seller", "courier"], horizontal=True, key=f"{prefix}to_{t.number}",
                      format_func=lambda x: "The seller (shop)" if x == "seller" else f"The courier ({t.carrier_name})")
        if st.button("✍️ Draft the message", key=f"{prefix}draft_{t.number}"):
            with st.spinner("Drafting..."):
                ss.texts[("let", t.number, to)] = letter(t, ins, to, language, tz)
        if ("let", t.number, to) in ss.texts:
            body, by = ss.texts[("let", t.number, to)]
            st.text_area("Draft (edit before sending; fill in the [brackets])", body, height=300,
                         key=f"{prefix}letter_{t.number}_{to}")
            st.download_button("Download .txt", body, file_name=f"parcel-{t.number}-{to}.txt",
                               key=f"{prefix}dl_{t.number}_{to}")
            st.caption(f"Written by {by}.")
    with right:
        st.subheader("Timeline")
        lines = []
        for e in t.events:
            where = f" · {e.location}" if e.location else ""
            lines.append(f"{m.ICON[e.status]} **{local(e.time, tz)}**  \n{e.description}{where}")
        st.markdown("\n\n".join(lines))


now = datetime.now(timezone.utc)

# ------------------------------------------------------------------ track tab
with tab_track:
    st.text_area("Tracking numbers, or the message they came in", key="paste", height=170,
                 placeholder="EE123456785IN\nor: 'Your order has shipped via Delhivery, AWB 1234567890123'")
    b1, b2, _ = st.columns([1, 1.6, 4])
    go = b1.button("🔎 Track", type="primary")
    b2.button("Load a demo message", on_click=load_demo)
    if go:
        found = extract_ids(ss.paste)
        ss.searched = True
        ss.found = [f.number for f in found]
        ss.cands = {f.number: f.candidates for f in found}
        for f in found:
            ss.carrier[f.number] = f.candidates[0].carrier_id if f.candidates else ""
        if found:
            run_tracking(ss.found)
    if ss.searched and not ss.found:
        st.warning("No tracking numbers found. Tracking numbers are usually 9-30 letters and digits, such as "
                   "EE123456785IN, 1Z… or a 10-14 digit AWB. Phone numbers, order ids, PIN codes and amounts are "
                   "ignored on purpose.")

    if ss.found:
        rows = []
        for n in ss.found:
            t = ss.results.get(n)
            ins = analyse(t, now) if t and t.state == m.OK else None
            rows.append({
                "Tracking number": n,
                "Carrier": (t.carrier_name if t and t.carrier_name else carrier_label(ss.carrier.get(n, ""))),
                "Status": f"{m.ICON[t.status]} {m.LABEL[t.status]}" if t and t.state == m.OK else
                {m.PENDING: "⏳ Waiting for data", m.ERROR: "❌ Error", m.LINK_ONLY: "🔗 Link only"}.get(
                    t.state if t else "", ""),
                "Last update": ago(t.latest.time, now) if t and t.latest else "",
                "Alert": "; ".join(a.title for a in ins.alerts if a.level != "info") if ins else "",
            })
        st.subheader(f"{len(rows)} parcel{'s' if len(rows) != 1 else ''} found")
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

        pick = st.selectbox("Details for", ss.found, key="pick")
        cands = ss.cands.get(pick, [])
        with st.container(border=True):
            options = [c.carrier_id for c in cands] + [""]
            current = ss.carrier.get(pick, "")
            if current not in options:
                options.insert(0, current)
            col_a, col_b = st.columns([2, 3])
            with col_a:
                labels = [next((f"{x.name} ({x.confidence:.0%})" for x in cands if x.carrier_id == c),
                               carrier_label(c)) for c in options]
                chosen = st.selectbox(
                    "Carrier" + (" (please confirm: several carriers use this format)" if is_ambiguous(cands) else ""),
                    labels, index=options.index(current), key=f"car_{pick}")
                choice = options[labels.index(chosen)]
                if choice != current:
                    ss.carrier[pick] = choice
                    run_tracking([pick])
                    st.rerun()
            with col_b:
                if cands:
                    with st.expander("Why this carrier?"):
                        for c in cands:
                            st.markdown(f"- **{c.name}** ({c.confidence:.0%}): {c.reason}")
                else:
                    st.caption("The format does not match a carrier this app knows. 17TRACK can still try to "
                               "auto-detect it.")
            l1, l2, _ = st.columns([1.3, 1.3, 3])
            if choice in CARRIERS:
                car = CARRIERS[choice]
                l1.link_button(f"Open on {car.name}" + ("" if car.deep_link else " (paste the number)"),
                               car.tracking_url(pick))
            l2.link_button("Open on 17TRACK", universal_url(pick))

            t = ss.results.get(pick)
            if t is not None:
                show_parcel(t, now, "t_")
                st.divider()
                w1, w2, _ = st.columns([2, 1, 3])
                nick = w1.text_input("Nickname", key=f"nick_{pick}", placeholder="e.g. Mum's birthday gift")
                if w2.button("⭐ Add to watchlist", key=f"add_{pick}"):
                    wl = watchlist()
                    wl.add(pick, nick, ss.carrier.get(pick, ""))
                    wl.update(t)
                    st.success("Added. Open the Watchlist tab to follow it.")

# ------------------------------------------------------------------ watchlist tab
with tab_watch:
    wl = watchlist()
    items = wl.items()
    if not items:
        st.info("Nothing here yet. Track a parcel and press 'Add to watchlist'.")
    else:
        if st.button("🔄 Refresh all", type="primary"):
            with st.spinner("Checking every parcel..."):
                res = track({i.number: i.carrier_id for i in items}, live=live)
                changed = sum(wl.update(t) for t in res.values())
            st.success(f"Checked {len(res)} parcel(s): {changed} changed since the last check.")
            items = wl.items()
        counts = pd.Series([i.status for i in items]).value_counts()
        cols = st.columns(len(counts))
        for col, (status, n) in zip(cols, counts.items()):
            col.metric(f"{m.ICON.get(status, '')} {m.LABEL.get(status, status)}", n)
        table = pd.DataFrame([{
            "Nickname": i.nickname, "Tracking number": i.number,
            "Carrier": i.tracking.carrier_name if i.tracking else carrier_label(i.carrier_id),
            "Status": f"{m.ICON.get(i.status, '')} {m.LABEL.get(i.status, i.status)}",
            "Last event": i.tracking.latest.description if i.tracking and i.tracking.latest else "",
            "Last event time": local(i.tracking.latest.time, tz) if i.tracking and i.tracking.latest else "",
            "Checked": local(i.checked_at, tz) if i.checked_at else "",
            "Changed": f"🆕 {i.change_note}" if i.changed else "",
        } for i in items])
        st.dataframe(table, hide_index=True, width="stretch")
        st.download_button("Download CSV", table.to_csv(index=False).encode("utf-8"), "parcels.csv", "text/csv")
        r1, r2 = st.columns([3, 1])
        names = {f"{i.nickname or i.number} ({i.number})": i.number for i in items}
        gone = [names[g] for g in r1.multiselect("Remove from the watchlist", list(names))]
        if r2.button("Remove", disabled=not gone):
            wl.remove(gone)
            st.rerun()
        st.subheader("Timeline")
        sel = names[st.selectbox("Parcel", list(names), key="wl_pick")]
        item = next(i for i in items if i.number == sel)
        if item.tracking:
            show_parcel(item.tracking, now, "w_")
        else:
            st.info("No tracking data saved for this parcel yet. Press 'Refresh all'.")
