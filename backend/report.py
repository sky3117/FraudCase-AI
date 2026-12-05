"""Evidence-linked investigation report. Every narrative sentence carries source references or it is not published."""
import re
from datetime import datetime
from . import nexus
from .config import nexus_enabled, NEXUS
from .safety import violations, DISCLAIMER

def _inr(x):
    return f"₹{x:,.0f}" if float(x).is_integer() else f"₹{x:,.2f}"

def _facts(case, evidence, txns, analysis):
    by_id = {t["txn_id"]: t for t in txns}
    inc = [by_id[i] for i in analysis["incident_txn_ids"] if i in by_id]
    inc.sort(key=lambda t: t["ts"] or "")
    return by_id, inc

def deterministic_sentences(case, evidence, txns, analysis):
    by_id, inc = _facts(case, evidence, txns, analysis)
    s = []
    comp_ev = next((e for e in evidence if e["kind"] in ("complaint_text", "voice")), None)
    c = (comp_ev or {}).get("extracted") or {}
    cref = comp_ev["ref"] if comp_ev else None
    if cref and c.get("summary"):
        s.append({"section": "Complaint", "text": c["summary"].replace("Customer reports", "The customer reports", 1) if c["summary"].startswith("Customer reports") else c["summary"], "refs": [cref]})
    if cref and c.get("caller_number"):
        s.append({"section": "Complaint", "text": f"The customer gives {c['caller_number']} as the caller's number; this has not been verified.", "refs": [cref]})
    debits = [t for t in inc if t["direction"] == "debit"]
    if debits:
        tot = sum(t["amount"] for t in debits)
        payees = sorted({t["payee_vpa"] or "unknown" for t in debits})
        first, last = debits[0]["ts"].replace("T", " "), debits[-1]["ts"].replace("T", " ")
        refs = [f"T:{t['txn_id']}" for t in debits]
        s.append({"section": "Transactions", "text": f"The bank records show {len(debits)} debit(s) totalling {_inr(tot)} between {first} and {last}, to {', '.join(payees)}.", "refs": refs})
        for t in debits:
            s.append({"section": "Transactions", "text": f"{t['ts'].replace('T',' ')}: debit of {_inr(t['amount'])} to {t['payee_name'] or t['payee_vpa'] or 'an unnamed payee'} ({t['payee_vpa'] or 'no UPI ID'}), status {t['status']}.", "refs": [f"T:{t['txn_id']}"]})
    for e in evidence:
        x = e.get("extracted") or {}
        if e["kind"] in ("screenshot", "sms") and x.get("doc_type") == "sms" and x.get("message_text"):
            s.append({"section": "Evidence", "text": f"An SMS image{' from ' + x['sender'] if x.get('sender') else ''} was supplied" + (f", timestamped {x['timestamp'].replace('T',' ')}" if x.get("timestamp") else "") + "; any OTP digits in it are masked in this system.", "refs": [e["ref"]]})
    for t in analysis["risk"]["triggered"]:
        refs = [f"T:{i}" for i in t["txn_ids"]] + t.get("evidence_refs", []) or ([cref] if cref else [])
        if refs:
            tag = " (customer-reported, unverified)" if t.get("customer_reported") else ""
            s.append({"section": "Risk indicators", "text": f"Rule {t['rule_id']} ({t['name']}) was triggered{tag}: {t['explanation']}", "refs": refs})
    for d in analysis["discrepancies"]:
        refs = []
        for v in d["values"]:
            for r in re.findall(r"(T:[^\s,]+|E\d+(?:\.\d+)?)", v["source"]):
                refs.append(r)
        refs = list(dict.fromkeys(refs))
        if d["type"] == "MISSING_INFO" or not refs:
            continue
        vals = "; ".join(f"{v['source']} states {v['value']}" for v in d["values"])
        s.append({"section": "Unresolved discrepancies", "text": f"{d['title']}: {vals}. This is unresolved and no value has been preferred.", "refs": refs})
    return s

LLM_SYS = ("You write the narrative section of a fraud-investigation case report for a bank analyst. "
           "STRICT RULES: use ONLY the facts provided; every sentence must cite refs from the provided refs list; "
           "never state or imply that fraud occurred, never accuse anyone, never promise refunds or account actions, "
           "never ask for OTP/PIN/passwords, never choose between conflicting values. Use words like 'reports', 'records show', 'unresolved'. "
           "Return JSON: {\"sentences\":[{\"text\":str,\"refs\":[str]}]} with 6-12 sentences.")

def _numbers(text):
    return set(re.findall(r"\d[\d,]*\.?\d*", text.replace("₹", "")))

def llm_sentences(case, evidence, txns, analysis, base):
    """Ask the report model for a narrative, then validate every sentence against the facts."""
    allowed = {r for s in base for r in s["refs"]}
    facts_text = " ".join(s["text"] for s in base)
    allowed_numbers = {n.rstrip(".,") for n in _numbers(facts_text)}
    try:
        j = nexus.chat_json(NEXUS["report_model"], LLM_SYS, str({"facts": base, "refs": sorted(allowed)})[:9000], max_tokens=1600)
    except Exception:
        return None, 0
    ok, blocked = [], 0
    for item in j.get("sentences", []):
        text, refs = (item.get("text") or "").strip(), [r for r in item.get("refs", []) if r in allowed]
        bad_numbers = [n for n in _numbers(text) if n.rstrip(".,") not in allowed_numbers and len(n.replace(",", "")) > 1]
        if not text or not refs or violations(text) or bad_numbers:
            blocked += 1
            continue
        ok.append({"section": "Narrative", "text": text, "refs": refs})
    return (ok if len(ok) >= 3 else None), blocked

def suggested_actions(analysis):
    acts = ["Review the unresolved discrepancies below and record a note against each before approving this report."]
    types = {d["type"] for d in analysis["discrepancies"]}
    trig = {t["rule_id"] for t in analysis["risk"]["triggered"]}
    if "R1_NEW_PAYEE" in trig:
        acts.append("Consider requesting payee-side KYC / account-linkage details through the bank's official inter-bank channel.")
    if "R2_RAPID_REPEAT" in trig or "R4_CUMULATIVE" in trig:
        acts.append("Consider reviewing device, session and IP logs for the debit window to see whether they were initiated from the customer's usual device.")
    if "R8_REPORTED_SOCIAL_ENG" in trig or "MISSING_INFO" in types:
        acts.append("Consider requesting call-detail records or the caller's number from the customer to complete the timeline.")
    if types & {"AMOUNT_MISMATCH", "TIMESTAMP_MISMATCH", "PAYEE_MISMATCH", "UNMATCHED_EVIDENCE"}:
        acts.append("Consider asking the customer to re-share original (uncropped) screenshots and cross-checking against the core banking export.")
    acts.append("Whether to escalate, and whether any account-level step is warranted under bank policy, is a decision for the fraud analyst.")
    return acts

def build_report(case, evidence, txns, analysis, use_ai=True):
    base = deterministic_sentences(case, evidence, txns, analysis)
    narrative, blocked, source = base, 0, "rule-based template"
    if use_ai and nexus_enabled():
        ai, blocked = llm_sentences(case, evidence, txns, analysis, base)
        if ai:
            narrative, source = ai + [s for s in base if s["section"] in ("Unresolved discrepancies",)], f"AI ({NEXUS['report_model']}), validated"
    # final guard on whatever we publish
    safe, extra_blocked = [], 0
    valid_refs = {e["ref"] for e in evidence} | {f"T:{t['txn_id']}" for t in txns}
    for s in narrative:
        s["refs"] = [r for r in s["refs"] if r in valid_refs]
        if violations(s["text"]) or not s["refs"]:
            extra_blocked += 1
            continue
        safe.append(s)
    missing = [d for d in analysis["discrepancies"] if d["type"] == "MISSING_INFO"]
    return {
        "case_id": case["id"], "generated_at": datetime.now().replace(microsecond=0).isoformat(), "status": "DRAFT - pending analyst review",
        "disclaimer": DISCLAIMER, "narrative_source": source, "blocked_claims": blocked + extra_blocked,
        "sentences": safe, "suggested_actions": suggested_actions(analysis),
        "missing_information": [{"id": d["id"], "title": d["title"]} for d in missing],
        "evidence_index": [{"ref": e["ref"], "kind": e["kind"], "filename": e["filename"]} for e in evidence],
        "risk": {"score": analysis["risk"]["score"], "band": analysis["risk"]["band"], "triggered": [{"rule_id": t["rule_id"], "name": t["name"], "explanation": t["explanation"], "txn_ids": t["txn_ids"]} for t in analysis["risk"]["triggered"]]},
        "chronology": [{"ts": e["ts"], "precision": e["precision"], "kind": e["kind"], "title": e["title"], "refs": e["source_refs"]} for e in analysis["timeline"]],
        "discrepancy_ids": [d["id"] for d in analysis["discrepancies"] if d["type"] != "MISSING_INFO"],
    }
