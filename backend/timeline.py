"""Chronological incident reconstruction: merges CSV transactions with complaint + screenshot/SMS evidence."""
from datetime import datetime, timedelta

KIND_LABEL = {"transaction": "Bank record", "screenshot": "Payment screenshot", "sms": "SMS", "complaint": "Customer complaint", "voice": "Voice complaint"}

def _fmt_amt(a):
    return f"₹{a:,.0f}" if float(a).is_integer() else f"₹{a:,.2f}"

def build(txns, evidence, complaint, incident_txn_ids, matches, incident_date=None):
    """Return list of timeline events sorted by time (undated events last, clearly marked).

    matches: {evidence_ref: txn_id} produced by reconcile.match_evidence.
    """
    events = []
    by_id = {t["txn_id"]: t for t in txns}
    inc = set(incident_txn_ids)
    # context window: +/- 30 min around incident transactions
    inc_times = [datetime.fromisoformat(by_id[i]["ts"]) for i in inc if i in by_id and by_id[i].get("ts")]
    lo = min(inc_times) - timedelta(minutes=30) if inc_times else None
    hi = max(inc_times) + timedelta(minutes=30) if inc_times else None

    for t in txns:
        if not t.get("ts"):
            continue
        dt = datetime.fromisoformat(t["ts"])
        in_inc = t["txn_id"] in inc
        near = lo and lo <= dt <= hi
        if not (in_inc or near):
            continue
        events.append({
            "id": f"T:{t['txn_id']}", "ts": t["ts"], "precision": "exact", "kind": "transaction",
            "title": f"{'Debit' if t['direction']=='debit' else 'Credit'} {_fmt_amt(t['amount'])} to {t['payee_name'] or t['payee_vpa'] or 'unknown payee'}",
            "detail": f"{t['payee_vpa'] or 'no VPA'} · {t['channel']} · {t['status']} · ref {t['txn_id']}",
            "amount": t["amount"], "source_refs": [f"T:{t['txn_id']}"], "payee": t["payee_vpa"],
            "flagged": in_inc, "txn_id": t["txn_id"],
        })

    for ev in evidence:
        x = ev.get("extracted") or {}
        ref = ev["ref"]
        if ev["kind"] in ("screenshot", "sms"):
            kind = "sms" if x.get("doc_type") == "sms" else "screenshot"
            if x.get("mode") == "unavailable":
                events.append({"id": ref, "ts": None, "precision": "none", "kind": kind, "title": f"{ev['filename']} could not be read automatically",
                               "detail": x.get("notes", ""), "amount": None, "source_refs": [ref], "flagged": False})
                continue
            if kind == "sms":
                title = "SMS received" + (f" from {x['sender']}" if x.get("sender") else "")
                detail = (x.get("message_text") or "")[:220]
            else:
                title = f"Screenshot shows {_fmt_amt(x['amount']) if x.get('amount') is not None else 'a payment'}" + (f" to {x['payee_name'] or x['payee_vpa']}" if (x.get("payee_name") or x.get("payee_vpa")) else "")
                detail = " · ".join(filter(None, [x.get("payee_vpa"), x.get("status"), f"ref {x['txn_ref']}" if x.get("txn_ref") else "no ref visible"]))
            events.append({"id": ref, "ts": x.get("timestamp"), "precision": "exact" if x.get("timestamp") else "none", "kind": kind,
                           "title": title, "detail": detail, "amount": x.get("amount"), "source_refs": [ref],
                           "matched_txn": matches.get(ref), "flagged": False, "payee": x.get("payee_vpa")})
        elif ev["kind"] in ("complaint_text", "voice"):
            c = ev.get("extracted") or {}
            for i, e in enumerate(c.get("events", []) or []):
                ts, prec = None, "none"
                tt = e.get("time_text")
                d = incident_date or (min(inc_times).date().isoformat() if inc_times else None)
                if tt and d:
                    try:
                        from dateutil import parser as dp
                        dt = dp.parse(f"{d} {tt}", fuzzy=True)
                        ts, prec = dt.replace(microsecond=0).isoformat(), "approx"
                    except Exception:
                        pass
                events.append({"id": f"{ref}.{i+1}", "ts": ts, "precision": prec, "kind": "voice" if ev["kind"] == "voice" else "complaint",
                               "title": e.get("description") or "Complaint statement",
                               "detail": (f"Customer said: “{tt}”" if tt else "No time stated") + (f" · date taken from incident date/CSV window" if prec == "approx" else ""),
                               "amount": e.get("amount"), "source_refs": [ref], "flagged": False})
    dated = sorted([e for e in events if e["ts"]], key=lambda e: (e["ts"], 0 if e["kind"] in ("complaint", "voice") else 1))
    undated = [e for e in events if not e["ts"]]
    for i, e in enumerate(dated + undated, 1):
        e["seq"] = i
    return dated + undated
