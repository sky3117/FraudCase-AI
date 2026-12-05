"""Evidence reconciliation. Detects contradictions and gaps and NEVER picks a winner.

Every discrepancy keeps all competing values visible with their sources. The analyst can acknowledge a
discrepancy with a note, but the underlying values are never overwritten or silently merged.
"""
from datetime import datetime
from . import nexus
from .config import nexus_enabled, NEXUS

def _dt(s):
    return datetime.fromisoformat(s) if s else None

def _inr(x):
    return f"₹{x:,.0f}" if float(x).is_integer() else f"₹{x:,.2f}"

def match_evidence(txns, evidence, tol_sec):
    """Link each payment screenshot to the most plausible CSV debit. Returns ({ref: txn_id}, {ref: how})."""
    debits = [t for t in txns if t["direction"] == "debit" and t.get("ts")]
    ids = {t["txn_id"].lower(): t for t in debits}
    matches, how = {}, {}
    for ev in evidence:
        if ev["kind"] != "screenshot":
            continue
        x = ev.get("extracted") or {}
        if x.get("doc_type") != "payment_app" or x.get("mode") == "unavailable":
            continue
        ref = x.get("txn_ref")
        if ref and ref.lower() in ids:
            matches[ev["ref"]] = ids[ref.lower()]["txn_id"]
            how[ev["ref"]] = "transaction reference"
            continue
        cands = []
        for t in debits:
            score = 0
            same_vpa = bool(x.get("payee_vpa")) and x["payee_vpa"] == t["payee_vpa"]
            same_amt = x.get("amount") is not None and abs(x["amount"] - t["amount"]) < 0.01
            gap = abs((_dt(x["timestamp"]) - _dt(t["ts"])).total_seconds()) if x.get("timestamp") else None
            if same_vpa:
                score += 2
            if same_amt:
                score += 2
            if gap is not None and gap <= max(tol_sec * 5, 600):
                score += 2 - min(gap / 1200, 1)
            if score >= 3:
                cands.append((score, gap if gap is not None else 1e9, t))
        if cands:
            cands.sort(key=lambda c: (-c[0], c[1]))
            matches[ev["ref"]] = cands[0][2]["txn_id"]
            how[ev["ref"]] = "payee/amount/time similarity (no usable reference)"
    # a txn may only be claimed by one screenshot as primary; duplicates are kept but noted by caller
    return matches, how

def _d(n, typ, sev, title, desc, values, **extra):
    return {"id": f"D{n}", "type": typ, "severity": sev, "title": title, "description": desc, "values": values,
            "status": "open", "origin": "rules", **extra}

def reconcile(txns, evidence, complaint, incident_txn_ids, tol_sec=120, amt_tol=0.0, use_ai=True):
    by_id = {t["txn_id"]: t for t in txns}
    inc = [by_id[i] for i in incident_txn_ids if i in by_id]
    inc.sort(key=lambda t: t["ts"] or "")
    matches, how = match_evidence(txns, evidence, tol_sec)
    out, n = [], 0

    def nxt():
        nonlocal n
        n += 1
        return n

    screenshots = [e for e in evidence if e["kind"] == "screenshot"]
    for ev in screenshots:
        x = ev.get("extracted") or {}
        if x.get("mode") == "unavailable":
            out.append(_d(nxt(), "UNREADABLE_EVIDENCE", "medium", f"{ev['filename']} could not be read",
                          "The image could not be parsed automatically. It is excluded from comparisons until an analyst reviews it.",
                          [{"source": ev["ref"], "field": "file", "value": ev["filename"]}]))
            continue
        if x.get("doc_type") != "payment_app":
            continue
        tid = matches.get(ev["ref"])
        if not tid:
            out.append(_d(nxt(), "UNMATCHED_EVIDENCE", "high", f"Screenshot {ev['ref']} matches no bank record",
                          "A payment shown in a screenshot could not be found in the transaction CSV. It may be missing from the export, or the screenshot may be inaccurate. Neither is assumed.",
                          [{"source": ev["ref"], "field": "amount", "value": _inr(x["amount"]) if x.get("amount") is not None else "not visible"},
                           {"source": ev["ref"], "field": "payee", "value": x.get("payee_vpa") or x.get("payee_name") or "not visible"},
                           {"source": "CSV", "field": "match", "value": "no matching debit"}]))
            continue
        t = by_id[tid]
        sref = ev["ref"]
        cref = f"T:{tid}"
        if x.get("amount") is not None and abs(x["amount"] - t["amount"]) > amt_tol + 0.001:
            out.append(_d(nxt(), "AMOUNT_MISMATCH", "high", f"Amount differs for {tid}",
                          f"Screenshot {sref} and the bank record disagree on the amount. Both values are kept; no value has been selected.",
                          [{"source": cref, "field": "amount", "value": _inr(t["amount"])}, {"source": sref, "field": "amount", "value": _inr(x["amount"])}],
                          txn_id=tid, match_basis=how[sref]))
        if x.get("timestamp") and t.get("ts"):
            gap = abs((_dt(x["timestamp"]) - _dt(t["ts"])).total_seconds())
            if gap > tol_sec:
                out.append(_d(nxt(), "TIMESTAMP_MISMATCH", "medium", f"Time differs for {tid}",
                              f"Screenshot time and bank record time are {int(gap//60)}m {int(gap%60):02d}s apart (tolerance {tol_sec}s).",
                              [{"source": cref, "field": "time", "value": t["ts"].replace("T", " ")}, {"source": sref, "field": "time", "value": x["timestamp"].replace("T", " ")}],
                              txn_id=tid))
        if x.get("payee_vpa") and t.get("payee_vpa") and x["payee_vpa"] != t["payee_vpa"]:
            out.append(_d(nxt(), "PAYEE_MISMATCH", "high", f"Payee ID differs for {tid}", "The UPI ID shown in the screenshot differs from the bank record.",
                          [{"source": cref, "field": "payee_vpa", "value": t["payee_vpa"]}, {"source": sref, "field": "payee_vpa", "value": x["payee_vpa"]}], txn_id=tid))
        elif x.get("payee_name") and t.get("payee_name") and x["payee_name"].strip().lower() != t["payee_name"].strip().lower():
            out.append(_d(nxt(), "PAYEE_MISMATCH", "medium", f"Payee name differs for {tid}", "The payee name in the screenshot differs from the bank record.",
                          [{"source": cref, "field": "payee_name", "value": t["payee_name"]}, {"source": sref, "field": "payee_name", "value": x["payee_name"]}], txn_id=tid))
        # missing fields on the screenshot itself
        miss = [lbl for k, lbl in (("txn_ref", "transaction reference"), ("timestamp", "timestamp"), ("payee_vpa", "payee UPI ID")) if not x.get(k)]
        if miss:
            out.append(_d(nxt(), "MISSING_INFO", "low", f"Screenshot {sref} lacks " + ", ".join(miss),
                          "Matching to the bank record relied on remaining fields" + (f" ({how[sref]})." if how.get(sref) else "."),
                          [{"source": sref, "field": m, "value": "not visible"} for m in miss]))

    # complaint vs records
    c = complaint or {}
    group = [t for t in inc if t["direction"] == "debit"]
    if c:
        gtotal = sum(t["amount"] for t in group)
        if c.get("claimed_total") is not None and group and abs(c["claimed_total"] - gtotal) > 0.5:
            out.append(_d(nxt(), "TOTAL_MISMATCH", "high", "Customer's stated loss differs from flagged debits",
                          "The loss the customer states does not equal the sum of debits grouped as the incident. Customer may be counting other debits or misremembering; both are kept.",
                          [{"source": c.get("_ref", "complaint"), "field": "claimed_total", "value": _inr(c["claimed_total"])},
                           {"source": "CSV " + ", ".join(f"T:{t['txn_id']}" for t in group), "field": "sum of incident debits", "value": _inr(gtotal)}]))
        if c.get("claimed_txn_count") and group and c["claimed_txn_count"] != len(group):
            out.append(_d(nxt(), "COUNT_MISMATCH", "medium", "Number of transactions differs",
                          "Customer states a different number of transactions than the statement groups as the incident.",
                          [{"source": c.get("_ref", "complaint"), "field": "claimed_txn_count", "value": str(c["claimed_txn_count"])},
                           {"source": "CSV", "field": "incident debit count", "value": str(len(group))}]))
        cv = (c.get("claimed_payee_vpa") or "").lower()
        if cv and group and cv not in {t["payee_vpa"] for t in group}:
            out.append(_d(nxt(), "PAYEE_MISMATCH", "high", "Payee named in complaint not in incident debits", "Customer-stated payee ID is absent from the grouped debits.",
                          [{"source": c.get("_ref", "complaint"), "field": "claimed_payee_vpa", "value": cv},
                           {"source": "CSV", "field": "incident payees", "value": ", ".join(sorted({t['payee_vpa'] or 'unknown' for t in group}))}]))
        for e in c.get("events", []) or []:
            a = e.get("amount")
            if a and not any(abs(a - t["amount"]) < 0.5 for t in group) and not (c.get("claimed_total") and abs(a - c["claimed_total"]) < 0.5):
                out.append(_d(nxt(), "AMOUNT_MISMATCH", "medium", f"Complaint mentions {_inr(a)} with no matching debit",
                              "An amount in the complaint matches neither an individual incident debit nor the stated total.",
                              [{"source": c.get("_ref", "complaint"), "field": "amount", "value": _inr(a)}, {"source": "CSV", "field": "incident debits", "value": ", ".join(_inr(t["amount"]) for t in group) or "none"}]))

    # coverage gaps
    shot_matched = set(matches.values())
    uncovered = [t for t in group if t["txn_id"] not in shot_matched]
    if group and uncovered and screenshots:
        out.append(_d(nxt(), "MISSING_INFO", "low", f"{len(uncovered)} incident debit(s) have no screenshot",
                      "These bank-record debits are not corroborated by any supplied screenshot.",
                      [{"source": f"T:{t['txn_id']}", "field": "screenshot", "value": "none supplied"} for t in uncovered]))
    has_sms = any((e.get("extracted") or {}).get("doc_type") == "sms" for e in evidence)
    if (c.get("otp_shared") or c.get("kyc_call")) and not has_sms:
        out.append(_d(nxt(), "MISSING_INFO", "medium", "No SMS evidence supplied", "Customer mentions an OTP/KYC contact but no SMS image was provided.", [{"source": "complaint", "field": "sms_evidence", "value": "none supplied"}]))
    if c.get("kyc_call"):
        out.append(_d(nxt(), "MISSING_INFO", "low", "No call records supplied", "A phone call is described, but no call log or caller details are in the evidence.",
                      [{"source": "complaint", "field": "caller_number", "value": c.get("caller_number") or "not stated"}]))
    for mdl in (c.get("missing_details") or []):
        out.append(_d(nxt(), "MISSING_INFO", "low", mdl, "Reported by the extraction step as not provided by the customer.", [{"source": c.get("_ref", "complaint"), "field": "detail", "value": "not provided"}]))
    nameless = [t for t in group if not t.get("payee_name")]
    if nameless:
        out.append(_d(nxt(), "MISSING_INFO", "low", "Payee name missing in bank record", "Some incident rows have no payee name.", [{"source": f"T:{t['txn_id']}", "field": "payee_name", "value": "blank"} for t in nameless]))
    if not c:
        out.append(_d(nxt(), "MISSING_INFO", "medium", "No complaint on file", "No complaint text or voice note was supplied.", [{"source": "case", "field": "complaint", "value": "none"}]))

    # optional AI second opinion (reconciliation model) - may add findings, can never remove or resolve any
    if use_ai and nexus_enabled() and (evidence or c):
        try:
            facts = {"transactions": [{"ref": f"T:{t['txn_id']}", "ts": t["ts"], "amount": t["amount"], "payee_vpa": t["payee_vpa"], "payee_name": t["payee_name"]} for t in group],
                     "evidence": [{"ref": e["ref"], "kind": e["kind"], "data": e.get("extracted")} for e in evidence if e["kind"] != "csv"]}
            sysm = ("You compare evidence for a fraud analyst. List additional inconsistencies or gaps NOT already obvious. Never decide which source is right, "
                    "never say fraud occurred. Return JSON: {\"findings\":[{\"title\":str,\"description\":str,\"refs\":[str]}]}. refs must come from the provided refs.")
            j = nexus.chat_json(NEXUS["reconcile_model"], sysm, str(facts)[:9000])
            valid = {f"T:{t['txn_id']}" for t in txns} | {e["ref"] for e in evidence}
            for f in (j.get("findings") or [])[:4]:
                refs = [r for r in f.get("refs", []) if r in valid]
                if refs and f.get("title"):
                    d = _d(nxt(), "AI_OBSERVATION", "low", f["title"], f.get("description", ""), [{"source": r, "field": "referenced", "value": "see source"} for r in refs])
                    d["origin"] = "ai"
                    out.append(d)
        except Exception:
            pass
    return out, matches, how
