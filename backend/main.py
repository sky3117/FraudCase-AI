"""FRAUDCASE API + static frontend server.  Run:  python run.py"""
import json
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from . import db, pipeline as pl, nexus, patterns, safety, rules as rules_mod
from .config import FRONTEND_DIR, NEXUS, nexus_enabled, SAMPLE_DIR

app = FastAPI(title="FRAUDCASE", version="1.0.0", description="AI-powered digital payment fraud investigation & case reporting assistant")
db.init()

def _err(e):
    return HTTPException(status_code=400, detail=str(e))

# ------------------------------------------------------------------ system
@app.get("/api/system/status")
def system_status():
    return {"nexus_enabled": nexus_enabled(), "mode": "nexus" if nexus_enabled() else "offline-demo",
            "models": {k: NEXUS[k] for k in ("vision_model", "stt_model", "extract_model", "reconcile_model", "report_model", "tts_model")} if nexus_enabled() else {},
            "samples_available": all((SAMPLE_DIR / f"case{i}" / "manifest.json").exists() for i in (1, 2, 3, 4)),
            "guardrails": ["Never declares fraud", "Never accuses individuals", "Never promises refunds", "Never freezes accounts or moves money", "Never asks for OTP/PIN/password", "Contradictions stay visible", "Analyst approval required"]}

@app.post("/api/system/test-nexus")
def test_nexus():
    return {"results": nexus.test_all()}

@app.get("/api/rules")
def get_rules():
    return pl.get_rules_config()

@app.put("/api/rules")
def put_rules(cfg: dict):
    base = pl.get_rules_config()
    ok_ids = {r["id"] for r in base["rules"]}
    for r in cfg.get("rules", []):
        if r.get("id") not in ok_ids:
            raise HTTPException(400, f"unknown rule {r.get('id')}")
    db.kv_set("rules_config", cfg)
    db.audit(None, "analyst", "rules_updated", "Rule configuration changed")
    return pl.get_rules_config()

@app.post("/api/rules/reset")
def reset_rules():
    db.kv_set("rules_config", None)
    return pl.get_rules_config()

# ------------------------------------------------------------------ cases
def _summary(c):
    a = db.one("SELECT data FROM analysis WHERE case_id=?", (c["id"],))
    risk = json.loads(a["data"])["risk"] if a else None
    n_ev = db.one("SELECT COUNT(*) n FROM evidence WHERE case_id=?", (c["id"],))["n"]
    return {**{k: c[k] for k in ("id", "customer_name", "customer_phone", "status", "created_at", "updated_at", "source")},
            "status_label": pl.STATUS_LABEL.get(c["status"], c["status"]), "evidence_count": n_ev,
            "risk_score": risk["score"] if risk else None, "risk_band": risk["band"] if risk else None,
            "triggered": len(risk["triggered"]) if risk else 0}

@app.get("/api/cases")
def list_cases():
    return [_summary(c) for c in db.q("SELECT * FROM cases ORDER BY created_at DESC, id DESC")]

@app.post("/api/cases")
def create_case(customer_name: str = Form(...), phone: str = Form(""), lang: str = Form("en"), complaint_text: str = Form(""), incident_date: str = Form(""), source: str = Form("analyst")):
    cid = pl.create_case(customer_name, phone, lang, complaint_text, incident_date or None, source)
    return {"id": cid}

@app.get("/api/cases/{cid}")
def get_case(cid: str):
    c = pl.get_case(cid)
    if not c:
        raise HTTPException(404, "case not found")
    ev = pl._load_evidence(cid)
    txns = db.q("SELECT txn_id,ts,amount,direction,payee_vpa,payee_name,channel,status,balance_after,source_ref FROM transactions WHERE case_id=? ORDER BY ts", (cid,))
    a = pl.get_analysis(cid)
    return {"case": {**c, "meta": json.loads(c["meta"] or "{}"), "status_label": pl.STATUS_LABEL.get(c["status"], c["status"])},
            "evidence": ev, "transactions": txns, "analysis": a, "report": pl.get_report(cid),
            "reviews": db.q("SELECT * FROM reviews WHERE case_id=? ORDER BY id DESC", (cid,)),
            "audit": db.q("SELECT * FROM audit WHERE case_id=? ORDER BY id DESC", (cid,)),
            "updates": db.q("SELECT * FROM updates WHERE case_id=? ORDER BY id DESC", (cid,))}

@app.delete("/api/cases/{cid}")
def delete_case(cid: str):
    for t in ("cases", "evidence", "transactions", "analysis", "acks", "reviews", "audit", "updates"):
        db.run(f"DELETE FROM {t} WHERE {'id' if t == 'cases' else 'case_id'}=?", (cid,))
    return {"deleted": cid}

@app.post("/api/cases/{cid}/evidence")
async def upload_evidence(cid: str, files: list[UploadFile] = File(...), transcript: str = Form(""), actor: str = Form("analyst")):
    if not pl.get_case(cid):
        raise HTTPException(404, "case not found")
    refs, errors = [], []
    for f in files:
        try:
            refs.append(pl.ingest_file(cid, f.filename, await f.read(), actor=actor, manual_transcript=transcript or None))
        except Exception as e:  # noqa
            errors.append({"file": f.filename, "error": str(e)})
    return {"refs": refs, "errors": errors}

@app.post("/api/cases/{cid}/complaint")
def set_complaint(cid: str, text: str = Form(...), actor: str = Form("analyst")):
    if not pl.get_case(cid):
        raise HTTPException(404)
    pl.add_complaint_text(cid, text, actor=actor)
    return {"ok": True}

@app.post("/api/cases/{cid}/evidence/{ref}/transcript")
def manual_transcript(cid: str, ref: str, transcript: str = Form(...)):
    try:
        pl.set_voice_transcript(cid, ref, transcript)
    except ValueError as e:
        raise _err(e)
    return {"ok": True}

@app.post("/api/cases/{cid}/evidence/{ref}/values")
def edit_values(cid: str, ref: str, doc_type: str = Form(""), amount: str = Form(""), timestamp: str = Form(""), payee_vpa: str = Form(""), payee_name: str = Form(""), txn_ref: str = Form(""), analyst: str = Form("Analyst")):
    try:
        pl.edit_evidence_values(cid, ref, {"doc_type": doc_type or "payment_app", "amount": amount, "timestamp": timestamp, "payee_vpa": payee_vpa, "payee_name": payee_name, "txn_ref": txn_ref}, analyst)
    except ValueError as e:
        raise _err(e)
    return {"ok": True}

@app.post("/api/safety/check")
def safety_check(text: str = Form(...)):
    v = safety.violations(text)
    return {"safe": not v, "violations": [{"reason": w, "matched": m} for w, m in v]}

@app.get("/api/evidence/{cid}/{ref}/file")
def evidence_file(cid: str, ref: str):
    e = db.one("SELECT path FROM evidence WHERE case_id=? AND ref=?", (cid, ref))
    if not e or not e["path"]:
        raise HTTPException(404)
    return FileResponse(e["path"])

@app.post("/api/cases/{cid}/analyze")
def analyze(cid: str, actor: str = Form("analyst")):
    if not pl.get_case(cid):
        raise HTTPException(404)
    return pl.analyze(cid, actor)

@app.post("/api/cases/{cid}/discrepancies/{did}/acknowledge")
def ack(cid: str, did: str, note: str = Form(...), analyst: str = Form("Analyst")):
    try:
        pl.ack_discrepancy(cid, did, note, analyst)
    except ValueError as e:
        raise _err(e)
    return {"ok": True}

@app.post("/api/cases/{cid}/report")
def make_report(cid: str, actor: str = Form("analyst")):
    if not pl.get_case(cid):
        raise HTTPException(404)
    return pl.generate_report(cid, actor)

@app.post("/api/cases/{cid}/review")
def review(cid: str, decision: str = Form(...), note: str = Form(...), analyst: str = Form("Analyst")):
    try:
        pl.record_review(cid, analyst, decision, note)
    except ValueError as e:
        raise _err(e)
    return {"ok": True, "status": pl.get_case(cid)["status"]}

@app.get("/api/cases/{cid}/update/draft")
def draft(cid: str, lang: str = "en"):
    return pl.draft_update(cid, lang)

@app.post("/api/cases/{cid}/update/publish")
def publish(cid: str, lang: str = Form("en"), text: str = Form(...), analyst: str = Form("Analyst")):
    try:
        pl.publish_update(cid, lang, text, analyst)
    except ValueError as e:
        raise _err(e)
    return {"ok": True}

@app.get("/api/cases/{cid}/update/audio")
def audio(cid: str, id: int = 0):
    try:
        data, mime = pl.update_audio(cid, id or None)
    except Exception as e:  # noqa
        raise HTTPException(501, f"Nexus text-to-speech unavailable ({e}). The browser voice is used instead.")
    return Response(content=data, media_type=mime)

@app.get("/api/cases/{cid}/evaluation")
def evaluation(cid: str):
    r = pl.evaluate_case(cid)
    if r is None:
        raise HTTPException(400, "Run the analysis first")
    return r

@app.get("/api/cases/{cid}/report/export", response_class=HTMLResponse)
def export_report(cid: str):
    from .export import render_report_html
    c = pl.get_case(cid)
    r = pl.get_report(cid)
    if not c or not r:
        raise HTTPException(404, "Generate the report first")
    return render_report_html(c, r, pl.get_analysis(cid), pl._load_evidence(cid), db.q("SELECT * FROM reviews WHERE case_id=? ORDER BY id", (cid,)))

# ------------------------------------------------------------------ customer portal
@app.post("/api/portal/complaint")
async def portal_complaint(customer_name: str = Form(...), phone: str = Form(...), lang: str = Form("en"), complaint_text: str = Form(""), files: list[UploadFile] = File(default=[])):
    if not complaint_text.strip() and not files:
        raise HTTPException(400, "Please describe what happened or attach a voice note / screenshots")
    cid = pl.create_case(customer_name, phone, lang, complaint_text, None, "portal")
    errs = []
    for f in files:
        try:
            pl.ingest_file(cid, f.filename, await f.read(), actor="customer")
        except Exception as e:  # noqa
            errs.append({"file": f.filename, "error": str(e)})
    pl.analyze(cid, "system")
    return {"case_ref": cid, "errors": errs}

@app.get("/api/portal/status")
def portal_status(case_ref: str, phone_last4: str):
    c = pl.get_case(case_ref.strip())
    digits = "".join(ch for ch in (c["customer_phone"] if c else "") if ch.isdigit())
    if not c or not phone_last4.strip() or not digits.endswith(phone_last4.strip()[-4:]) or len(phone_last4.strip()) < 4:
        raise HTTPException(404, "We could not find a complaint with those details")
    u = pl.latest_update(c["id"])
    steps = ["received", "under review", "analyst decision"]
    stage = 3 if c["status"] in ("approved", "escalated", "more_info_needed", "closed") and u else (2 if c["status"] != "received" or True else 1)
    return {"case_ref": c["id"], "submitted_at": c["created_at"], "stage": stage, "steps": steps,
            "update": {"text": u["text"], "lang": u["lang"], "ts": u["ts"], "id": u["id"]} if u else None,
            "default_text": pl.UPDATE_TEXT[c["customer_lang"] if c["customer_lang"] in pl.UPDATE_TEXT else "en"]["under_review"].format(ref=c["id"])}

@app.get("/api/portal/audio")
def portal_audio(case_ref: str, phone_last4: str):
    portal_status(case_ref, phone_last4)
    return audio(case_ref.strip())

# ------------------------------------------------------------------ cross-case, stats, demo
@app.get("/api/patterns")
def get_patterns():
    return patterns.find_patterns()

@app.get("/api/stats")
def stats():
    cases = [_summary(c) for c in db.q("SELECT * FROM cases")]
    dist = {"Low": 0, "Medium": 0, "High": 0, "Critical": 0, "Not analysed": 0}
    for c in cases:
        dist[c["risk_band"] or "Not analysed"] += 1
    by_status = {}
    for c in cases:
        by_status[c["status_label"]] = by_status.get(c["status_label"], 0) + 1
    rule_hits = {}
    for row in db.q("SELECT data FROM analysis"):
        for t in json.loads(row["data"])["risk"]["triggered"]:
            rule_hits[t["name"]] = rule_hits.get(t["name"], 0) + 1
    open_disc = 0
    for row in db.q("SELECT case_id FROM analysis"):
        a = pl.get_analysis(row["case_id"])
        open_disc += sum(1 for d in a["discrepancies"] if d["status"] == "open" and d["type"] != "MISSING_INFO")
    return {"total": len(cases), "awaiting_review": sum(1 for c in cases if c["status"] in ("pending_review", "analysis_ready")),
            "high_risk": sum(1 for c in cases if c["risk_band"] in ("High", "Critical")), "open_discrepancies": open_disc,
            "distribution": dist, "by_status": by_status, "rule_hits": rule_hits, "recent": cases[:6], "patterns": len(patterns.find_patterns())}

@app.post("/api/demo/load/{n}")
def demo_load(n: int):
    try:
        return {"id": pl.load_demo(n)}
    except ValueError as e:
        raise _err(e)

@app.post("/api/demo/load-all")
def demo_all():
    return {"ids": [pl.load_demo(i) for i in (1, 2, 3, 4)]}

@app.get("/api/sample/{n}/{filename}")
def sample_file(n: int, filename: str):
    p = SAMPLE_DIR / f"case{n}" / filename
    if not p.is_file() or ".." in filename:
        raise HTTPException(404)
    return FileResponse(p)

@app.get("/")
def index():
    return FileResponse(FRONTEND_DIR / "index.html")

app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
