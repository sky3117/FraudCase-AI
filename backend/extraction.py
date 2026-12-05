"""Multimodal intake: CSV, screenshots, SMS images, voice complaints -> structured evidence."""
import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path
from dateutil import parser as dtparse
from . import nexus
from .config import nexus_enabled, NEXUS
from .safety import redact_secrets

# --------------------------------------------------------------------------- helpers
def parse_ts(value):
    """Parse many timestamp formats -> naive ISO string (all times treated as IST). None if unparsable."""
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() in ("null", "none", "nan", "n/a", "-"):
        return None
    try:
        # ISO-style (year first) must NOT use dayfirst, otherwise 2026-11-12 becomes 11 Dec.
        iso_like = bool(re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}", s))
        dt = dtparse.parse(s, dayfirst=not iso_like, yearfirst=iso_like, fuzzy=True)
        return dt.replace(tzinfo=None, microsecond=0).isoformat()
    except Exception:
        return None

def to_float(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d.\-]", "", str(v))
    try:
        return float(s) if s not in ("", "-", ".") else None
    except Exception:
        return None

VPA_RX = re.compile(r"[A-Za-z0-9._\-]{2,}@[A-Za-z]{2,}")

# --------------------------------------------------------------------------- CSV
_COLS = {
    "txn_id": ["txn_id", "transaction_id", "txnid", "id", "reference", "ref", "utr", "ref_no"],
    "ts": ["timestamp", "datetime", "date_time", "txn_time", "time", "date", "txn_date"],
    "amount": ["amount", "amt", "debit", "value", "txn_amount"],
    "direction": ["direction", "type", "dr_cr", "txn_type"],
    "payee_vpa": ["payee_vpa", "vpa", "beneficiary_vpa", "payee_upi", "payee", "to_vpa", "counterparty_vpa"],
    "payee_name": ["payee_name", "beneficiary", "beneficiary_name", "counterparty", "name"],
    "channel": ["channel", "mode", "method"],
    "status": ["status", "result"],
    "balance_after": ["balance_after", "balance", "closing_balance"],
}

def parse_csv_bytes(raw: bytes):
    text = raw.decode("utf-8-sig", errors="replace")
    rdr = csv.DictReader(io.StringIO(text))
    if not rdr.fieldnames:
        raise ValueError("CSV has no header row")
    headers = {h: h.strip().lower().replace(" ", "_") for h in rdr.fieldnames}
    inv = {}
    for canon, aliases in _COLS.items():
        for h, norm in headers.items():
            if norm in aliases and canon not in inv:
                inv[canon] = h
    missing = [c for c in ("ts", "amount") if c not in inv]
    if missing:
        raise ValueError(f"CSV is missing required column(s): {', '.join(missing)}. Found: {', '.join(rdr.fieldnames)}")
    rows = []
    for i, r in enumerate(rdr, start=1):
        get = lambda k: (r.get(inv[k]) or "").strip() if k in inv else ""
        ts = parse_ts(get("ts"))
        amt = to_float(get("amount"))
        if amt is None:
            continue
        d = get("direction").lower()
        direction = "credit" if d in ("cr", "credit", "received", "in") else "debit"
        vpa = get("payee_vpa")
        if vpa and not VPA_RX.fullmatch(vpa):
            m = VPA_RX.search(vpa)
            vpa = m.group(0) if m else vpa
        rows.append({
            "txn_id": get("txn_id") or f"ROW{i}", "ts": ts, "amount": abs(amt), "direction": direction,
            "payee_vpa": vpa.lower(), "payee_name": get("payee_name"), "channel": get("channel") or "UPI",
            "status": (get("status") or "success").lower(),
            "balance_after": to_float(get("balance_after")), "raw": json.dumps(r),
        })
    return rows

# --------------------------------------------------------------------------- screenshots / SMS images
IMAGE_SYSTEM = (
    "You are an evidence extraction engine for a bank fraud-investigation desk. You read ONE screenshot "
    "(payment-app screen or SMS) and return ONLY a JSON object. Extract exactly what is visible; never guess. "
    "Use null for anything not visible. Never output OTP/PIN digits - write ****** instead."
)
IMAGE_USER = (
    "Return JSON with keys: doc_type ('payment_app' | 'sms' | 'other'), amount (number or null), "
    "timestamp (ISO 8601 like 2026-11-14T14:21:10 or null), payee_vpa (string|null), payee_name (string|null), "
    "txn_ref (transaction/UTR id or null), status ('success'|'failed'|'pending'|null), direction ('debit'|'credit'|null), "
    "sender (SMS sender id or phone number or null), message_text (full visible text with secrets masked, or null), "
    "mentions_otp (boolean), notes (anything missing/blurred/ambiguous)."
)

def _read_png_demo(path):
    """Offline demo mode: sample screenshots carry their ground-truth as PNG metadata."""
    try:
        from PIL import Image
        im = Image.open(path)
        blob = im.info.get("fraudcase_demo")
        if blob:
            return json.loads(blob)
    except Exception:
        pass
    return None

def extract_image(path):
    mode = "nexus"
    data = None
    if nexus_enabled():
        try:
            data = nexus.vision_json(path, IMAGE_SYSTEM, IMAGE_USER)
        except Exception as e:  # noqa
            data = {"_error": str(e)}
    if data is None or "_error" in (data or {}):
        demo = _read_png_demo(path)
        if demo:
            data, mode = demo, "offline-demo"
        else:
            err = (data or {}).get("_error", "Nexus not configured")
            return {"doc_type": "other", "mode": "unavailable", "needs_manual_review": True,
                    "notes": f"Could not read this image automatically ({err}). Add NEXUS_API_KEY or have the analyst enter details."}
    out = {
        "doc_type": data.get("doc_type") or "other",
        "amount": to_float(data.get("amount")),
        "timestamp": parse_ts(data.get("timestamp")),
        "payee_vpa": (data.get("payee_vpa") or "").lower() or None,
        "payee_name": data.get("payee_name") or None,
        "txn_ref": data.get("txn_ref") or None,
        "status": data.get("status"),
        "direction": data.get("direction"),
        "sender": data.get("sender"),
        "message_text": redact_secrets(data.get("message_text") or "") or None,
        "mentions_otp": bool(data.get("mentions_otp")),
        "notes": data.get("notes") or "",
        "mode": mode,
    }
    return out

# --------------------------------------------------------------------------- complaint (text / voice)
COMPLAINT_SYSTEM = (
    "You extract facts from a customer's fraud complaint for a bank analyst. Return ONLY JSON. "
    "Report only what the customer states. Do not decide whether fraud occurred. Never output OTP digits."
)
COMPLAINT_USER = (
    "Complaint text (may be Hinglish/Hindi/English):\n---\n{text}\n---\n"
    "Return JSON keys: summary (neutral 1-2 sentences, use 'customer reports'), "
    "events (list of {{time_text: string|null, description: string, amount: number|null}} in the order stated), "
    "claimed_total (number|null), claimed_txn_count (integer|null), claimed_payee_vpa (string|null), "
    "claimed_payee_name (string|null), caller_number (string|null), otp_shared (boolean), kyc_call (boolean), "
    "missing_details (list of strings describing facts the customer did not provide, e.g. exact time, payee)."
)

_NUMWORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5}

def _regex_complaint(text):
    t = text or ""
    low = t.lower()
    amounts = []
    for m in re.finditer(r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)|([\d,]{3,}(?:\.\d+)?)\s*(?:rupees|rupaye|rupay|rs\b|₹)", t, re.I):
        v = to_float(m.group(1) or m.group(2))
        if v:
            amounts.append(v)
    uniq = []
    for a in amounts:
        if a not in uniq:
            uniq.append(a)
    claimed_total = max(uniq) if uniq else None
    cnt = None
    m = re.search(r"(\d+|one|two|three|four|five|ek|do|teen|char|chaar|paanch|panch)\s*(?:separate\s*)?(?:upi\s*)?(?:transactions?|transaction|txns?|payments?|baar|times)", low)
    if m:
        w = m.group(1)
        cnt = int(w) if w.isdigit() else _NUMWORDS.get(w)
    times = re.findall(r"(\d{1,2}[:.]\d{2}\s*(?:am|pm)?|\d{1,2}\s*(?:am|pm|baje))", low)
    vpas = [v.lower() for v in VPA_RX.findall(t)]
    phone = re.search(r"(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}", t)
    otp = bool(re.search(r"\botp\b|one.?time", low)) and bool(re.search(r"shar|bata|diya|gave|told|share|send|bhej|dia|read it out", low))
    if re.search(r"(?:not|never|n't|no|nahi|nahin|without)\W+(?:\w+\W+){0,3}(?:shar|told|gave|give|bata|send|bhej)", low) and not re.search(r"(?:but|then|later)\W+(?:\w+\W+){0,3}(?:shared|told|gave)", low):
        otp = False
    kyc = "kyc" in low
    events = []
    first_time = times[0].strip() if times else None
    if kyc or "call" in low:
        events.append({"time_text": first_time, "description": "Customer reports receiving a call" + (" about KYC" if kyc else ""), "amount": None})
    if otp:
        events.append({"time_text": times[1].strip() if len(times) > 1 else None, "description": "Customer reports sharing an OTP with the caller", "amount": None})
    if uniq:
        events.append({"time_text": times[-1].strip() if len(times) > 2 else None,
                       "description": f"Customer reports a loss of ₹{claimed_total:,.0f}" + (f" across {cnt} transactions" if cnt else ""), "amount": claimed_total})
    missing = []
    if not times:
        missing.append("Exact time of the call / debits not stated")
    if not vpas:
        missing.append("Payee UPI ID not stated by customer")
    if not phone:
        missing.append("Caller phone number not stated")
    return {
        "summary": ("Customer reports " + ("a KYC-related call, " if kyc else "a suspicious call, ") + ("sharing an OTP, " if otp else "") +
                    (f"and a loss of ₹{claimed_total:,.0f}." if claimed_total else "and an unspecified loss.")),
        "events": events, "claimed_total": claimed_total, "claimed_txn_count": cnt,
        "claimed_payee_vpa": vpas[0] if vpas else None, "claimed_payee_name": None,
        "caller_number": phone.group(0) if phone else None, "otp_shared": otp, "kyc_call": kyc,
        "missing_details": missing, "mode": "rule-based",
    }

def extract_complaint(text):
    text = redact_secrets(text or "")
    if nexus_enabled() and text.strip():
        try:
            j = nexus.chat_json(NEXUS["extract_model"], COMPLAINT_SYSTEM, COMPLAINT_USER.format(text=text[:6000]))
            j["claimed_total"] = to_float(j.get("claimed_total"))
            j["claimed_payee_vpa"] = (j.get("claimed_payee_vpa") or "").lower() or None
            j["otp_shared"] = bool(j.get("otp_shared"))
            j["kyc_call"] = bool(j.get("kyc_call"))
            j.setdefault("events", [])
            j.setdefault("missing_details", [])
            j["mode"] = "nexus"
            return j
        except Exception:
            pass
    return _regex_complaint(text)

def transcribe_audio(path, manual_transcript=None):
    """Voice complaint -> text. Uses Nexus whisper; falls back to a sidecar .txt or manual transcript."""
    if manual_transcript and manual_transcript.strip():
        return manual_transcript.strip(), "manual"
    if nexus_enabled():
        try:
            return nexus.transcribe(path), "nexus"
        except Exception as e:  # noqa
            err = str(e)
    else:
        err = "Nexus not configured"
    side = Path(path).with_suffix(".txt")
    if side.exists():
        return side.read_text(encoding="utf-8"), "sidecar"
    return "", f"unavailable: {err}"
