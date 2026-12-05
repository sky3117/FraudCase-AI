"""Run:  pip install pytest && pytest -q"""
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend.main import app
from backend import safety, rules as R, extraction as X, pipeline as pl

client = TestClient(app)
CREATED = []

@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for cid in CREATED:
        client.delete(f"/api/cases/{cid}")

def demo(n):
    cid = client.post(f"/api/demo/load/{n}").json()["id"]
    CREATED.append(cid)
    return cid

def case(cid):
    return client.get(f"/api/cases/{cid}").json()

# ---------- safety
def test_guardrails_block_fraud_verdicts_and_promises():
    for bad in ["Fraud is confirmed on this account.", "Your refund will be credited tomorrow.", "Please share your OTP to verify.", "He is a fraudster."]:
        assert safety.violations(bad), bad

def test_guardrails_allow_neutral_and_warning_text():
    for ok in ["The records show three debits within six minutes.", "Never share your OTP, PIN or password with anyone.", "Customer reports sharing an OTP."]:
        assert not safety.violations(ok), ok

def test_otp_is_masked():
    assert "482915" not in safety.redact_secrets("482915 is your OTP for adding payee. Valid for 10 minutes. Do not share.")
    assert "123456" not in safety.redact_secrets("my otp is 123456")

# ---------- parsing
def test_iso_dates_are_not_parsed_day_first():
    assert X.parse_ts("2026-11-12 08:12:26") == "2026-11-12T08:12:26"
    assert X.parse_ts("14 Nov 2026, 02:21:10 PM") == "2026-11-14T14:21:10"

def test_csv_accepts_flexible_headers():
    rows = X.parse_csv_bytes(b"Date,Amount,Beneficiary VPA,Type\n2026-11-14 10:00:00,500,shop@ybl,debit\n")
    assert rows[0]["amount"] == 500 and rows[0]["payee_vpa"] == "shop@ybl"
    with pytest.raises(ValueError):
        X.parse_csv_bytes(b"foo,bar\n1,2\n")

# ---------- rules
def _tx(i, ts, amt, vpa="x@ybl"):
    return {"txn_id": f"T{i}", "ts": ts, "amount": amt, "direction": "debit", "payee_vpa": vpa, "payee_name": "", "status": "success", "balance_after": None}

def test_rapid_repeat_rule_fires_and_explains():
    hist = [_tx(i, f"2026-11-{i + 1:02d}T10:00:00", 200, "shop@ybl") for i in range(10)]
    burst = [_tx(20, "2026-11-14T14:00:00", 9000), _tx(21, "2026-11-14T14:02:00", 9000), _tx(22, "2026-11-14T14:04:00", 9000)]
    r = R.evaluate(hist + burst, None, R.default_config(), "2026-11-14")
    ids = {t["rule_id"] for t in r["triggered"]}
    assert {"R1_NEW_PAYEE", "R2_RAPID_REPEAT", "R4_CUMULATIVE"} <= ids
    assert all(t["explanation"] for t in r["triggered"])

def test_rules_can_be_disabled():
    cfg = R.default_config()
    for x in cfg["rules"]:
        x["enabled"] = False
    assert R.evaluate([_tx(1, "2026-11-14T14:00:00", 99999)], None, cfg)["score"] == 0

# ---------- end-to-end on the sample cases
def test_case1_matches_brief_scenario_and_is_consistent():
    c = case(demo(1))
    a = c["analysis"]
    debits = [t for t in c["transactions"] if t["txn_id"] in a["incident_txn_ids"]]
    assert len(debits) == 3 and sum(t["amount"] for t in debits) == 48000
    rules = {t["rule_id"] for t in a["risk"]["triggered"]}
    assert {"R1_NEW_PAYEE", "R2_RAPID_REPEAT", "R9_OTP_TO_DEBIT"} <= rules
    assert not [d for d in a["discrepancies"] if d["type"] != "MISSING_INFO"]

def test_case2_flags_contradictions_without_resolving_them():
    c = case(demo(2))
    types = {d["type"] for d in c["analysis"]["discrepancies"]}
    assert {"AMOUNT_MISMATCH", "TIMESTAMP_MISMATCH", "PAYEE_MISMATCH", "TOTAL_MISMATCH"} <= types
    amount = next(d for d in c["analysis"]["discrepancies"] if d["type"] == "AMOUNT_MISMATCH")
    assert len(amount["values"]) == 2 and amount["status"] == "open"
    assert {v["value"] for v in amount["values"]} == {"₹15,000", "₹25,000"}

def test_approval_is_blocked_until_each_contradiction_has_a_note():
    cid = demo(2)
    client.post(f"/api/cases/{cid}/report", data={"actor": "t"})
    r = client.post(f"/api/cases/{cid}/review", data={"decision": "approve", "note": "ok", "analyst": "t"})
    assert r.status_code == 400 and "unacknowledged" in r.json()["detail"]
    for d in case(cid)["analysis"]["discrepancies"]:
        if d["type"] != "MISSING_INFO":
            assert client.post(f"/api/cases/{cid}/discrepancies/{d['id']}/acknowledge", data={"note": "seen", "analyst": "t"}).status_code == 200
    assert client.post(f"/api/cases/{cid}/review", data={"decision": "approve", "note": "ok", "analyst": "t"}).status_code == 200
    # acknowledging never changes the values
    amount = next(d for d in case(cid)["analysis"]["discrepancies"] if d["type"] == "AMOUNT_MISMATCH")
    assert amount["status"] == "acknowledged" and len(amount["values"]) == 2

def test_every_report_sentence_cites_a_real_source_and_is_safe():
    cid = demo(2)
    rep = client.post(f"/api/cases/{cid}/report", data={"actor": "t"}).json()
    c = case(cid)
    valid = {e["ref"] for e in c["evidence"]} | {f"T:{t['txn_id']}" for t in c["transactions"]}
    assert rep["sentences"]
    for s in rep["sentences"]:
        assert s["refs"] and set(s["refs"]) <= valid and not safety.violations(s["text"])

def test_customer_update_needs_decision_and_passes_guardrails():
    cid = demo(1)
    assert client.post(f"/api/cases/{cid}/update/publish", data={"lang": "en", "text": "hello", "analyst": "t"}).status_code == 400
    client.post(f"/api/cases/{cid}/report", data={"actor": "t"})
    assert client.post(f"/api/cases/{cid}/review", data={"decision": "escalate", "note": "needs specialist", "analyst": "t"}).status_code == 200
    bad = client.post(f"/api/cases/{cid}/update/publish", data={"lang": "en", "text": "Your refund will be credited. Share your OTP.", "analyst": "t"})
    assert bad.status_code == 400
    for lang in ("en", "hi", "pa"):
        d = client.get(f"/api/cases/{cid}/update/draft?lang={lang}").json()
        assert client.post(f"/api/cases/{cid}/update/publish", data={"lang": lang, "text": d["text"], "analyst": "t"}).status_code == 200

def test_portal_needs_matching_phone_digits():
    cid = demo(1)
    assert client.get(f"/api/portal/status?case_ref={cid}&phone_last4=0000").status_code == 404
    assert client.get(f"/api/portal/status?case_ref={cid}&phone_last4=4821").status_code == 200

def test_sms_otp_digits_never_stored():
    c = case(demo(1))
    sms = next(e for e in c["evidence"] if e["extracted"].get("doc_type") == "sms")
    assert "482915" not in (sms["extracted"]["message_text"] or "")

def test_manual_screenshot_correction_changes_findings_and_keeps_original():
    cid = demo(1)
    c = case(cid)
    shot = next(e for e in c["evidence"] if e["kind"] == "screenshot")
    r = client.post(f"/api/cases/{cid}/evidence/{shot['ref']}/values", data={"doc_type": "payment_app", "amount": "17000", "timestamp": shot["extracted"]["timestamp"], "payee_vpa": shot["extracted"]["payee_vpa"], "payee_name": shot["extracted"]["payee_name"], "txn_ref": shot["extracted"]["txn_ref"], "analyst": "t"})
    assert r.status_code == 200
    client.post(f"/api/cases/{cid}/analyze", data={"actor": "t"})
    c = case(cid)
    assert any(d["type"] == "AMOUNT_MISMATCH" for d in c["analysis"]["discrepancies"])
    edited = next(e for e in c["evidence"] if e["ref"] == shot["ref"])
    assert edited["extracted"]["original_extracted"]["amount"] == 18000

def test_cross_case_pattern_detects_shared_payee():
    demo(1); demo(3)
    pats = client.get("/api/patterns").json()
    assert any(p["type"] == "Shared payee" and p["key"] == "kycsupport7781@ybl" for p in pats)

def test_evaluation_scores_reference_timeline():
    cid = demo(1)
    client.post(f"/api/cases/{cid}/report", data={"actor": "t"})
    ev = client.get(f"/api/cases/{cid}/evaluation").json()
    assert ev["timeline"]["accuracy"] == 100 and ev["unsupported_claims"]["published"] == 0
