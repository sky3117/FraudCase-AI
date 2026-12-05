"""Optional enhancement: cross-case fraud pattern identification."""
import json
from . import db

def find_patterns():
    cases = db.q("SELECT id, customer_name FROM cases")
    name = {c["id"]: c["customer_name"] for c in cases}
    payee, caller, amounts = {}, {}, {}
    for row in db.q("SELECT case_id, data FROM analysis"):
        a = json.loads(row["data"])
        txns = {t["txn_id"]: t for t in db.q("SELECT * FROM transactions WHERE case_id=?", (row["case_id"],))}
        for tid in a.get("incident_txn_ids", []):
            t = txns.get(tid)
            if t and t["direction"] == "debit" and t["payee_vpa"]:
                payee.setdefault(t["payee_vpa"], {}).setdefault(row["case_id"], []).append(t)
                amounts.setdefault(t["amount"], set()).add(row["case_id"])
    for e in db.q("SELECT case_id, extracted FROM evidence WHERE kind IN ('complaint_text','voice')"):
        n = (json.loads(e["extracted"]) or {}).get("caller_number")
        if n:
            caller.setdefault("".join(ch for ch in n if ch.isdigit())[-10:], set()).add(e["case_id"])
    out = []
    for vpa, d in payee.items():
        if len(d) >= 2:
            total = sum(t["amount"] for ts in d.values() for t in ts)
            out.append({"type": "Shared payee", "key": vpa, "cases": sorted(d), "customers": [name.get(c, c) for c in sorted(d)],
                        "detail": f"{len(d)} separate cases sent money to {vpa} (combined {total:,.0f} INR across incident debits).", "severity": "high"})
    for num, cs in caller.items():
        if len(cs) >= 2:
            out.append({"type": "Shared caller number", "key": num, "cases": sorted(cs), "customers": [name.get(c, c) for c in sorted(cs)],
                        "detail": f"The same caller number appears in {len(cs)} complaints.", "severity": "high"})
    for amt, cs in amounts.items():
        if len(cs) >= 3:
            out.append({"type": "Repeated amount", "key": f"{amt:,.0f}", "cases": sorted(cs), "customers": [name.get(c, c) for c in sorted(cs)],
                        "detail": f"An identical debit of {amt:,.0f} INR appears in {len(cs)} cases.", "severity": "medium"})
    out.sort(key=lambda p: (p["severity"] != "high", -len(p["cases"])))
    return out
