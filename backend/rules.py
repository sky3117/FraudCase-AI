"""Transparent, configurable, rule-based fraud-risk indicators.

No ML score. Every triggered rule carries a plain-English explanation and the exact transactions that triggered it.
The result is an ADVISORY indicator score - never a fraud verdict.
"""
import copy
import statistics
from datetime import datetime, timedelta

DEFAULT_CONFIG = {
    "rules": [
        {"id": "R1_NEW_PAYEE", "name": "New payee", "enabled": True, "weight": 20,
         "description": "Debit to a payee with no earlier history in the supplied statement.",
         "params": {"window_hours": 24, "min_history_days": 7}},
        {"id": "R2_RAPID_REPEAT", "name": "Repeated transactions in a short period", "enabled": True, "weight": 25,
         "description": "Several debits inside a short time window.",
         "params": {"min_count": 3, "window_minutes": 10, "scope": "any"}},
        {"id": "R3_HIGH_AMOUNT", "name": "Single amount above threshold", "enabled": True, "weight": 15,
         "description": "A single debit at or above a fixed amount.",
         "params": {"threshold": 10000}},
        {"id": "R4_CUMULATIVE", "name": "Cumulative amount in window", "enabled": True, "weight": 15,
         "description": "Total debited inside a rolling window crosses a limit.",
         "params": {"threshold": 25000, "window_minutes": 60}},
        {"id": "R5_BASELINE", "name": "Far above customer's usual spend", "enabled": True, "weight": 10,
         "description": "Debit is many times the customer's median earlier debit.",
         "params": {"multiplier": 8, "min_history_txns": 5}},
        {"id": "R6_ODD_HOURS", "name": "Unusual hours", "enabled": False, "weight": 5,
         "description": "Debit made in the small hours.",
         "params": {"start_hour": 0, "end_hour": 5}},
        {"id": "R7_BALANCE_DRAIN", "name": "Account balance drained", "enabled": True, "weight": 10,
         "description": "Debits in the window consumed most of the available balance.",
         "params": {"drain_pct": 60, "window_minutes": 60}},
        {"id": "R8_REPORTED_SOCIAL_ENG", "name": "Customer-reported social engineering", "enabled": True, "weight": 10,
         "description": "Customer states an unsolicited KYC/verification call and/or OTP sharing (unverified, customer-reported).",
         "params": {}},
        {"id": "R9_OTP_TO_DEBIT", "name": "Debit soon after an OTP message", "enabled": True, "weight": 10,
         "description": "A debit follows an OTP SMS shown in the evidence within a few minutes (links the SMS image to the bank record).",
         "params": {"max_gap_minutes": 15}},
    ],
    "bands": {"medium": 25, "high": 50, "critical": 75},
    "analysis_window_days": 3,
    "reconcile_time_tolerance_sec": 120,
    "reconcile_amount_tolerance": 0.0,
}

def default_config():
    return copy.deepcopy(DEFAULT_CONFIG)

def _dt(s):
    return datetime.fromisoformat(s)

def _inr(x):
    return f"₹{x:,.0f}" if float(x).is_integer() else f"₹{x:,.2f}"

def _dur(seconds):
    seconds = int(seconds)
    m, s = divmod(seconds, 60)
    return f"{m}m {s:02d}s" if m else f"{s}s"

def _windows(debits, minutes):
    """Yield (start_idx, end_idx) maximal windows where first..last timestamp spread <= minutes."""
    n = len(debits)
    j = 0
    for i in range(n):
        j = max(j, i)
        while j + 1 < n and (_dt(debits[j + 1]["ts"]) - _dt(debits[i]["ts"])).total_seconds() <= minutes * 60:
            j += 1
        yield i, j

def evaluate(txns, complaint, config, incident_date=None, sms_events=None):
    """txns: list of dicts (all statement rows). complaint: extracted complaint dict or None."""
    rules = {r["id"]: r for r in config["rules"]}
    dated = [t for t in txns if t.get("ts")]
    dated.sort(key=lambda t: t["ts"])
    debits = [t for t in dated if t["direction"] == "debit" and t["status"] in ("success", "completed", "settled", "ok")]
    triggered, not_triggered = [], []
    # Rules judge the recent analysis window; earlier statement rows are the customer's baseline/history.
    win_days = int(config.get("analysis_window_days", 3))
    window_start = None
    if dated:
        end_dt = _dt(dated[-1]["ts"])
        base_day = end_dt
        if incident_date:
            try:
                base_day = datetime.fromisoformat(incident_date)
            except ValueError:
                base_day = end_dt
        window_start = base_day.replace(hour=0, minute=0, second=0) - timedelta(days=win_days - 1)
    all_debits = debits
    debits = [t for t in debits if window_start is None or _dt(t["ts"]) >= window_start]

    def add(rid, txn_ids, explanation, extra=None):
        r = rules[rid]
        d = {"rule_id": rid, "name": r["name"], "weight": r["weight"], "explanation": explanation,
             "txn_ids": sorted(set(txn_ids), key=lambda x: x), "params": r["params"], "customer_reported": False}
        d.update(extra or {})
        triggered.append(d)

    def skip(rid, why):
        r = rules[rid]
        not_triggered.append({"rule_id": rid, "name": r["name"], "weight": r["weight"], "reason": why, "enabled": r["enabled"]})

    def enabled(rid):
        if not rules[rid]["enabled"]:
            skip(rid, "Rule disabled in configuration")
            return False
        return True

    ds = dated[0]["ts"] if dated else None

    # R1 new payee: payee appears in the recent window but never in the history before it
    rid = "R1_NEW_PAYEE"
    if enabled(rid):
        p = rules[rid]["params"]
        hits, details = [], []
        if dated:
            anchor_start = window_start
            history = [t for t in dated if _dt(t["ts"]) < anchor_start]
            if history and (anchor_start - _dt(history[0]["ts"])).days >= p["min_history_days"]:
                known = {t["payee_vpa"] for t in history if t["payee_vpa"]}
                first_seen = {}
                for t in dated:
                    if _dt(t["ts"]) >= anchor_start and t["payee_vpa"] and t["payee_vpa"] not in known and t["payee_vpa"] not in first_seen:
                        first_seen[t["payee_vpa"]] = t
                for vpa, ft in first_seen.items():
                    if ft["direction"] != "debit":
                        continue
                    grp = [t for t in debits if t["payee_vpa"] == vpa and (_dt(t["ts"]) - _dt(ft["ts"])).total_seconds() <= p["window_hours"] * 3600]
                    hits += [t["txn_id"] for t in grp]
                    details.append(f"{vpa} first appears on {ft['ts'].replace('T', ' ')} with no history in the {(anchor_start - _dt(history[0]['ts'])).days} days before ({len(grp)} debit(s) within {p['window_hours']}h of first contact)")
        if hits:
            add(rid, hits, "Payee(s) with no earlier history in the statement: " + "; ".join(details) + ".")
        else:
            skip(rid, "Every recent debit payee already appears earlier in the statement (or history is too short to judge)")

    # R2 rapid repeats
    rid = "R2_RAPID_REPEAT"
    if enabled(rid):
        p = rules[rid]["params"]
        best, hits = None, set()
        pools = [debits]
        if p.get("scope") == "same_payee":
            by = {}
            for t in debits:
                by.setdefault(t["payee_vpa"], []).append(t)
            pools = list(by.values())
        for pool in pools:
            for i, j in _windows(pool, p["window_minutes"]):
                cnt = j - i + 1
                if cnt >= p["min_count"]:
                    grp = pool[i:j + 1]
                    hits |= {t["txn_id"] for t in grp}
                    span = (_dt(grp[-1]["ts"]) - _dt(grp[0]["ts"])).total_seconds()
                    tot = sum(t["amount"] for t in grp)
                    if not best or cnt > best[0] or (cnt == best[0] and tot > best[1]):
                        best = (cnt, tot, span, grp[0]["ts"])
        if hits:
            add(rid, hits, f"{best[0]} debits totalling {_inr(best[1])} within {_dur(best[2])} starting {best[3].replace('T', ' ')} "
                           f"(rule: at least {p['min_count']} debits within {p['window_minutes']} min).")
        else:
            skip(rid, f"No window of {p['min_count']}+ debits inside {p['window_minutes']} minutes")

    # R3 high amount
    rid = "R3_HIGH_AMOUNT"
    if enabled(rid):
        th = rules[rid]["params"]["threshold"]
        grp = [t for t in debits if t["amount"] >= th]
        if grp:
            add(rid, [t["txn_id"] for t in grp], f"{len(grp)} debit(s) at or above {_inr(th)}: " + ", ".join(_inr(t["amount"]) for t in grp) + ".")
        else:
            skip(rid, f"No single debit reaches {_inr(th)}")

    # R4 cumulative
    rid = "R4_CUMULATIVE"
    if enabled(rid):
        p = rules[rid]["params"]
        best = None
        for i, j in _windows(debits, p["window_minutes"]):
            grp = debits[i:j + 1]
            tot = sum(t["amount"] for t in grp)
            if tot >= p["threshold"] and (not best or tot > best[0]):
                best = (tot, grp)
        if best:
            add(rid, [t["txn_id"] for t in best[1]], f"{_inr(best[0])} debited across {len(best[1])} transaction(s) inside {p['window_minutes']} minutes (limit {_inr(p['threshold'])}).")
        else:
            skip(rid, f"No {p['window_minutes']}-minute window reaches {_inr(p['threshold'])}")

    # R5 baseline
    rid = "R5_BASELINE"
    if enabled(rid):
        p = rules[rid]["params"]
        hits, med_used = [], None
        for t in debits:
            hist = [x["amount"] for x in all_debits if _dt(x["ts"]) < _dt(t["ts"]) and (_dt(t["ts"]) - _dt(x["ts"])).total_seconds() > 3600]
            if len(hist) >= p["min_history_txns"]:
                med = statistics.median(hist)
                if med > 0 and t["amount"] >= p["multiplier"] * med:
                    hits.append(t["txn_id"])
                    med_used = med
        if hits:
            add(rid, hits, f"{len(hits)} debit(s) at least {p['multiplier']}x the customer's earlier median debit ({_inr(med_used)}).")
        else:
            skip(rid, "Debits are within the customer's usual range, or history is too short")

    # R6 odd hours
    rid = "R6_ODD_HOURS"
    if enabled(rid):
        p = rules[rid]["params"]
        grp = [t for t in debits if p["start_hour"] <= _dt(t["ts"]).hour < p["end_hour"]]
        if grp:
            add(rid, [t["txn_id"] for t in grp], f"{len(grp)} debit(s) between {p['start_hour']:02d}:00 and {p['end_hour']:02d}:00.")
        else:
            skip(rid, "No debits in the configured night window")

    # R7 balance drain
    rid = "R7_BALANCE_DRAIN"
    if enabled(rid):
        p = rules[rid]["params"]
        best = None
        for i, j in _windows(debits, p["window_minutes"]):
            grp = debits[i:j + 1]
            if len(grp) < 2 or any(t.get("balance_after") is None for t in grp):
                continue
            tot = sum(t["amount"] for t in grp)
            before = grp[-1]["balance_after"] + tot
            pct = 100 * tot / before if before > 0 else 0
            if pct >= p["drain_pct"] and (not best or pct > best[0]):
                best = (pct, tot, before, grp)
        if best:
            add(rid, [t["txn_id"] for t in best[3]], f"{_inr(best[1])} of an estimated {_inr(best[2])} balance ({best[0]:.0f}%) left the account inside {p['window_minutes']} minutes.")
        else:
            skip(rid, "No window drains the configured share of balance (or balance column missing)")

    # R8 customer reported social engineering
    rid = "R8_REPORTED_SOCIAL_ENG"
    if enabled(rid):
        if complaint and (complaint.get("otp_shared") or complaint.get("kyc_call")):
            bits = []
            if complaint.get("kyc_call"):
                bits.append("an unsolicited KYC/verification call")
            if complaint.get("otp_shared"):
                bits.append("sharing an OTP")
            add(rid, [], "Customer reports " + " and ".join(bits) + ". This is customer-stated and not independently verified.", {"customer_reported": True})
        else:
            skip(rid, "Complaint does not mention a KYC call or OTP sharing (or no complaint supplied)")

    # R9 OTP SMS -> debit gap (multimodal: SMS screenshot timestamp vs bank record)
    rid = "R9_OTP_TO_DEBIT"
    if enabled(rid):
        p = rules[rid]["params"]
        hit = None
        for sm in sorted(sms_events or [], key=lambda x: x["ts"]):
            after = [t for t in debits if 0 <= (_dt(t["ts"]) - _dt(sm["ts"])).total_seconds() <= p["max_gap_minutes"] * 60]
            if after:
                hit = (sm, after[0])
                break
        if hit:
            gap = (_dt(hit[1]["ts"]) - _dt(hit[0]["ts"])).total_seconds()
            add(rid, [hit[1]["txn_id"]], f"The first debit ({_inr(hit[1]['amount'])}) came {_dur(gap)} after an OTP SMS timestamped {hit[0]['ts'].replace('T', ' ')}.", {"evidence_refs": [hit[0]["ref"]]})
        else:
            skip(rid, "No OTP SMS image with a timestamp is followed by a debit inside the configured gap")

    raw = sum(t["weight"] for t in triggered)
    score = min(100, raw)
    b = config["bands"]
    band = "Critical" if score >= b["critical"] else "High" if score >= b["high"] else "Medium" if score >= b["medium"] else "Low"
    return {"score": score, "raw_score": raw, "band": band, "triggered": triggered, "not_triggered": not_triggered,
            "note": "Advisory indicator score from transparent rules. It is not a fraud determination."}
