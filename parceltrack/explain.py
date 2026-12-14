"""Plain-language status summary and a draft message to the seller or courier.

With Claude: any language, written only from the tracking events and the rule-based insights.
Offline: built-in templates. The summary has English, Hindi and Malayalam; the letter is English.
Carrier event texts are quoted as the carrier wrote them (usually English).
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Optional

from . import llm
from . import models as m
from .insights import Insights
from .normalize import local, local_date

LANGUAGES = ["English", "Hindi", "Malayalam", "Tamil", "Telugu", "Kannada", "Bengali", "Marathi", "Gujarati",
             "Urdu", "Arabic", "Spanish", "French", "Portuguese", "Indonesian", "Swahili"]
OFFLINE_LANGUAGES = ["English", "Hindi", "Malayalam"]

T = {
    "English": dict(
        status={
            m.INFO_RECEIVED: "A shipping label has been created, but the courier has not picked the parcel up yet.",
            m.IN_TRANSIT: "Your parcel is on its way.",
            m.OUT_FOR_DELIVERY: "Your parcel is out for delivery today.",
            m.DELIVERED: "Your parcel has been delivered.",
            m.EXCEPTION: "There is a problem with your parcel that needs attention.",
            m.RETURNED: "Your parcel is going back (or has gone back) to the seller.",
            m.UNKNOWN: "The status of your parcel is not clear yet.",
        },
        last="Last update ({when}): {desc}{place}.",
        eta_carrier="The carrier expects delivery between {start} and {end}.",
        eta_estimate="Estimated delivery (our rough guess, not the carrier's): {start} to {end}.",
        overdue="It is running about {n} day(s) later than usual for this kind of service.",
        heading="What to do now",
        none="Nothing to do right now. Check again later.",
        action={},           # English uses the full steps from the insights
    ),
    "Hindi": dict(
        status={
            m.INFO_RECEIVED: "पार्सल का लेबल बन गया है, लेकिन कूरियर ने अभी इसे उठाया नहीं है।",
            m.IN_TRANSIT: "आपका पार्सल रास्ते में है।",
            m.OUT_FOR_DELIVERY: "आपका पार्सल आज डिलीवरी के लिए निकल चुका है।",
            m.DELIVERED: "आपका पार्सल डिलीवर हो चुका है।",
            m.EXCEPTION: "आपके पार्सल में एक समस्या है और ध्यान देने की ज़रूरत है।",
            m.RETURNED: "आपका पार्सल विक्रेता को वापस भेजा जा रहा है (या भेज दिया गया है)।",
            m.UNKNOWN: "अभी पार्सल की स्थिति साफ़ नहीं है।",
        },
        last="आख़िरी अपडेट ({when}): {desc}{place}।",
        eta_carrier="कूरियर के अनुसार डिलीवरी {start} से {end} के बीच होगी।",
        eta_estimate="अनुमानित डिलीवरी (हमारा अंदाज़ा, कूरियर का नहीं): {start} से {end}।",
        overdue="यह इस तरह की सेवा के सामान्य समय से लगभग {n} दिन देर से चल रहा है।",
        heading="अब क्या करें",
        none="अभी कुछ करने की ज़रूरत नहीं है। बाद में फिर से जाँच करें।",
        action={
            "delivered": "अगर पार्सल नहीं मिला, तो परिवार या पड़ोसियों से पूछें और 48 घंटे के अंदर विक्रेता से संपर्क करें।",
            "returned": "रिफ़ंड या दोबारा भेजने के लिए विक्रेता से संपर्क करें।",
            "customs": "कूरियर के SMS या ईमेल में ड्यूटी की जानकारी देखें। ड्यूटी सिर्फ़ कूरियर की आधिकारिक वेबसाइट या "
                       "डाकघर पर ही भरें; किसी निजी UPI ID पर पैसे न भेजें।",
            "failed": "आज ही कूरियर को ट्रैकिंग नंबर के साथ पूरा पता, लैंडमार्क और फ़ोन नंबर दें और दोबारा डिलीवरी के लिए कहें।",
            "stalled": "कई दिनों से कोई अपडेट नहीं है। ट्रैकिंग नंबर के साथ विक्रेता से संपर्क करें।",
            "not_picked": "विक्रेता से पूछें कि पार्सल कब भेजा जाएगा।",
            "out_today": "फ़ोन चालू रखें; डिलीवरी एजेंट कॉल कर सकता है।",
        },
    ),
    "Malayalam": dict(
        status={
            m.INFO_RECEIVED: "പാഴ്സലിന്റെ ലേബൽ തയ്യാറായി, പക്ഷേ കൊറിയർ ഇതുവരെ അത് എടുത്തിട്ടില്ല.",
            m.IN_TRANSIT: "നിങ്ങളുടെ പാഴ്സൽ യാത്രയിലാണ്.",
            m.OUT_FOR_DELIVERY: "നിങ്ങളുടെ പാഴ്സൽ ഇന്ന് ഡെലിവറിക്കായി പുറപ്പെട്ടിട്ടുണ്ട്.",
            m.DELIVERED: "നിങ്ങളുടെ പാഴ്സൽ ഡെലിവർ ചെയ്തു.",
            m.EXCEPTION: "നിങ്ങളുടെ പാഴ്സലിന് ഒരു പ്രശ്നമുണ്ട്, ശ്രദ്ധിക്കേണ്ടതുണ്ട്.",
            m.RETURNED: "നിങ്ങളുടെ പാഴ്സൽ വിൽപ്പനക്കാരന് തിരികെ അയയ്ക്കുന്നു (അല്ലെങ്കിൽ അയച്ചു).",
            m.UNKNOWN: "പാഴ്സലിന്റെ നില ഇപ്പോൾ വ്യക്തമല്ല.",
        },
        last="അവസാന അപ്ഡേറ്റ് ({when}): {desc}{place}.",
        eta_carrier="കൊറിയർ പറയുന്ന ഡെലിവറി സമയം: {start} മുതൽ {end} വരെ.",
        eta_estimate="ഏകദേശ ഡെലിവറി (ഞങ്ങളുടെ കണക്ക്, കൊറിയറിന്റേതല്ല): {start} മുതൽ {end} വരെ.",
        overdue="ഇത്തരം സേവനത്തിന് സാധാരണ എടുക്കുന്നതിനേക്കാൾ ഏകദേശം {n} ദിവസം വൈകി.",
        heading="ഇനി എന്ത് ചെയ്യണം",
        none="ഇപ്പോൾ ഒന്നും ചെയ്യേണ്ടതില്ല. പിന്നീട് വീണ്ടും പരിശോധിക്കുക.",
        action={
            "delivered": "പാഴ്സൽ കിട്ടിയില്ലെങ്കിൽ വീട്ടുകാരോടും അയൽക്കാരോടും ചോദിക്കുക, 48 മണിക്കൂറിനുള്ളിൽ "
                         "വിൽപ്പനക്കാരനെ ബന്ധപ്പെടുക.",
            "returned": "റീഫണ്ടിനോ വീണ്ടും അയയ്ക്കാനോ വിൽപ്പനക്കാരനെ ബന്ധപ്പെടുക.",
            "customs": "ഡ്യൂട്ടി വിവരങ്ങൾക്കായി കൊറിയറിന്റെ SMS അല്ലെങ്കിൽ ഇമെയിൽ നോക്കുക. ഡ്യൂട്ടി കൊറിയറിന്റെ ഔദ്യോഗിക "
                       "വെബ്സൈറ്റിലോ പോസ്റ്റ് ഓഫീസിലോ മാത്രം അടയ്ക്കുക; ഒരു വ്യക്തിഗത UPI ID-യിലേക്ക് പണം അയയ്ക്കരുത്.",
            "failed": "ഇന്നുതന്നെ ട്രാക്കിംഗ് നമ്പർ സഹിതം കൊറിയറിനെ ബന്ധപ്പെട്ട് പൂർണ്ണ വിലാസം, ലാൻഡ്മാർക്ക്, ഫോൺ നമ്പർ "
                      "എന്നിവ നൽകി വീണ്ടും ഡെലിവറി ആവശ്യപ്പെടുക.",
            "stalled": "കുറച്ചു ദിവസമായി അപ്ഡേറ്റ് ഇല്ല. ട്രാക്കിംഗ് നമ്പർ സഹിതം വിൽപ്പനക്കാരനെ ബന്ധപ്പെടുക.",
            "not_picked": "പാഴ്സൽ എപ്പോൾ അയയ്ക്കുമെന്ന് വിൽപ്പനക്കാരനോട് ചോദിക്കുക.",
            "out_today": "ഫോൺ ഓണാക്കി വയ്ക്കുക; ഡെലിവറി ഏജന്റ് വിളിച്ചേക്കാം.",
        },
    ),
}


def offline_summary(t: m.Tracking, ins: Optional[Insights], language: str, tz: str) -> str:
    lang = language if language in T else "English"
    L = T[lang]
    lines = [f"**{L['status'][t.status]}**"]
    if t.latest:
        e = t.latest
        lines.append(L["last"].format(when=local(e.time, tz), desc=e.description,
                                      place=f", {e.location}" if e.location else ""))
    if ins and ins.eta.start and ins.eta.end:
        key = "eta_carrier" if ins.eta.source == "carrier" else "eta_estimate"
        lines.append(L[key].format(start=local_date(ins.eta.start, tz), end=local_date(ins.eta.end, tz)))
    if ins and ins.eta.overdue_days:
        lines.append(L["overdue"].format(n=ins.eta.overdue_days))
    lines.append(f"\n**{L['heading']}**")
    alerts = ins.alerts if ins else []
    if not alerts:
        lines.append(f"- {L['none']}")
    for a in alerts:
        if lang == "English":
            lines.append(f"- **{a.title}.** " + " ".join(a.steps))
        elif a.kind in L["action"]:
            lines.append(f"- {L['action'][a.kind]}")
    return "\n".join(lines)


def facts(t: m.Tracking, ins: Optional[Insights], tz: str, max_events: int = 30) -> dict:
    """Everything Claude may use, and nothing else."""
    return dict(
        tracking_number=t.number, carrier=t.carrier_name, status=m.LABEL[t.status],
        carrier_sub_status=t.sub_status or None,
        origin_country=t.origin_country or None, destination_country=t.destination_country or None,
        events_newest_first=[dict(time=local(e.time, tz), description=e.description, location=e.location or None)
                             for e in t.events[:max_events]],
        days_in_transit=round(ins.days_in_transit, 1) if ins and ins.days_in_transit is not None else None,
        days_since_last_scan=round(ins.last_scan_age_days, 1) if ins and ins.last_scan_age_days is not None else None,
        stalled=ins.stalled if ins else None,
        delivery_window=dict(
            start=local_date(ins.eta.start, tz) if ins and ins.eta.start else None,
            end=local_date(ins.eta.end, tz) if ins and ins.eta.end else None,
            source=("carrier's own estimate" if ins.eta.source == "carrier" else "rough rule-of-thumb estimate")
            if ins and ins.eta.source else None,
            note=ins.eta.note if ins else None,
        ),
        alerts=[dict(title=a.title, steps=a.steps) for a in (ins.alerts if ins else [])],
        carrier_notice=t.carrier_tips or None,
        time_zone=tz,
    )


SUMMARY_SYSTEM = (
    "You explain parcel tracking to ordinary people, many of them reading in their own language. Use ONLY the "
    "facts in the JSON you are given. Never invent dates, places, reasons, phone numbers, websites or amounts. "
    "If something is unknown, say it is not known. Keep the tracking number, the carrier name and dates exactly "
    "as given. Remind people never to pay customs duty to personal UPI IDs or bank accounts if customs is "
    "involved. Write plainly, without jargon."
)


def summary(t: m.Tracking, ins: Optional[Insights], language: str, tz: str) -> tuple[str, str]:
    """(markdown, written_by)."""
    prompt = (
        f"Write in {language}. Two parts in Markdown:\n"
        "1. A bold one-line status, then 1-3 short sentences: where the parcel is, the latest event with its "
        "date, and the delivery window (say clearly if it is only an estimate).\n"
        "2. A bold heading meaning 'What to do now' in that language, then at most 4 short bullet points based "
        "on the alerts. If there are no alerts, one bullet saying nothing is needed yet.\n\n"
        f"Facts (JSON):\n{json.dumps(facts(t, ins, tz), ensure_ascii=False, indent=1)}"
    )
    text = llm.generate_text(SUMMARY_SYSTEM, prompt, max_tokens=4000)
    if text:
        return text, "Claude"
    note = "" if language in OFFLINE_LANGUAGES else f"\n\n_Offline mode has no {language} template; shown in English._"
    return offline_summary(t, ins, language, tz) + note, "built-in template"


# ---------------------------------------------------------------- letter
LETTER_SYSTEM = (
    "You draft short, polite, firm messages from a customer about a parcel. Use ONLY the facts given. Never "
    "invent order numbers, names, addresses, dates, amounts or promises; where something is needed but not "
    "given, write a placeholder in square brackets such as [Order number] or [Your name]. Always include the "
    "tracking number and carrier, and cite the relevant tracking events with their dates. Ask for one clear, "
    "reasonable action. Plain text, no Markdown headings."
)


def _situation(ins: Optional[Insights]) -> str:
    kinds = [a.kind for a in ins.alerts] if ins else []
    for k in ("customs", "failed", "returned", "stalled", "not_picked", "delivered", "out_today"):
        if k in kinds:
            return k
    return "update"


ASK = {
    "seller": {
        "customs": "Could you please tell me the exact customs duty to be paid and the official way to pay it, "
                   "and share the commercial invoice if customs asks for it?",
        "failed": "The courier reports a failed delivery attempt. Please confirm my address and phone number with "
                  "the courier and ask them to re-attempt delivery: [Full address with landmark], [Phone number].",
        "returned": "The parcel is being returned to you. Please let me know whether you will re-send it or refund "
                    "me, and by when.",
        "stalled": "The tracking has shown no movement for {age} days. Please raise an investigation with the "
                   "courier, and if it cannot be located, send a replacement or refund me.",
        "not_picked": "The label was created on {first} but the parcel has not been picked up yet. Could you tell "
                      "me when it will be dispatched?",
        "delivered": "The tracking shows the parcel as delivered, but I have not received it. Please open a "
                     "'delivered but not received' claim with the courier.",
        "out_today": "The parcel is out for delivery. Please ask the courier to call me on [Phone number] before "
                     "arriving.",
        "update": "Could you please share an update on when it will arrive?",
    },
    "courier": {
        "customs": "Please tell me the duty amount and the official way to pay it, and what documents you need "
                   "from me to release the parcel.",
        "failed": "I am available to receive the parcel. Please re-attempt delivery to: [Full address with "
                  "landmark]. My phone number is [Phone number].",
        "returned": "Please confirm whether the return can still be stopped so the parcel can be delivered to me "
                    "at [Full address].",
        "stalled": "The tracking has shown no movement for {age} days. Please check where the parcel is and "
                   "update the tracking.",
        "not_picked": "The label was created on {first}, but there is no pickup scan yet. Please confirm the "
                      "pickup date.",
        "delivered": "The tracking shows the parcel as delivered, but I have not received it. Please share the "
                     "proof of delivery (photo, signature or GPS location) and investigate.",
        "out_today": "Please ask the delivery agent to call me on [Phone number] before arriving.",
        "update": "Could you please share an update on when it will be delivered?",
    },
}


def offline_letter(t: m.Tracking, ins: Optional[Insights], to: str, tz: str) -> str:
    sit = _situation(ins)
    first = t.events[-1] if t.events else None
    age = int(ins.last_scan_age_days) if ins and ins.last_scan_age_days is not None else 0
    ask = ASK[to][sit].format(age=age, first=local_date(first.time, tz) if first else "[date]")
    recent = "\n".join(f"- {local(e.time, tz)}: {e.description}" + (f" ({e.location})" if e.location else "")
                       for e in t.events[:4])
    greet = "Dear Seller," if to == "seller" else f"Dear {t.carrier_name or 'Courier'} Customer Care,"
    subject = f"Subject: Parcel {t.number} ({t.carrier_name or 'carrier unknown'}): {m.LABEL[t.status].lower()}"
    order = "\nOrder number: [Order number]" if to == "seller" else ""
    return (f"{subject}\n\n{greet}\n\nI am writing about my parcel with tracking number {t.number}"
            f"{' sent with ' + t.carrier_name if t.carrier_name else ''}.{order}\n\n"
            f"The latest tracking updates are:\n{recent or '- (no tracking events yet)'}\n\n{ask}\n\n"
            "Thank you for your help.\n\nKind regards,\n[Your name]\n[Phone number]")


def letter(t: m.Tracking, ins: Optional[Insights], to: str, language: str, tz: str) -> tuple[str, str]:
    """(text, written_by). ``to`` is "seller" or "courier"."""
    who = "the seller (the shop that sent the parcel)" if to == "seller" else f"the courier ({t.carrier_name})"
    prompt = (f"Write a message in {language} from the customer to {who}. The situation is: {_situation(ins)}. "
              "Include a subject line. Keep it under 180 words.\n\n"
              f"Facts (JSON):\n{json.dumps(facts(t, ins, tz, max_events=8), ensure_ascii=False, indent=1)}")
    text = llm.generate_text(LETTER_SYSTEM, prompt, max_tokens=3000)
    if text:
        return text, "Claude"
    note = "" if language == "English" else f"\n\n(Offline mode writes letters in English only.)"
    return offline_letter(t, ins, to, tz) + note, "built-in template"
