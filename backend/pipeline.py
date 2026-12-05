"""Case lifecycle: ingest evidence -> analyse -> report -> analyst review -> customer update."""
import hashlib
import json
import random
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from . import db, extraction, rules as rules_mod, timeline as tl, reconcile as rec, report as rep, safety, nexus
from .config import UPLOAD_DIR, SAMPLE_DIR, nexus_enabled

IMG = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
AUD = {".wav", ".mp3", ".m4a", ".webm", ".ogg", ".aac", ".flac", ".mp4"}

STATUS_LABEL = {
    "received": "Received", "analysis_ready": "Analysis ready", "pending_review": "Awaiting analyst review",
    "approved": "Review complete", "escalated": "Escalated", "more_info_needed": "More information needed", "closed": "Closed",
}

# ---------------------------------------------------------------- cases
def new_case_id():
    return f"FC-{datetime.now():%y%m%d}-{random.randint(1000, 9999)}"

def create_case(customer_name, phone="", lang="en", complaint_text="", incident_date=None, source="analyst", meta=None):
    cid = new_case_id()
    while db.one("SELECT id FROM cases WHERE id=?", (cid,)):
        cid = new_case_id()
    t = db.now()
    db.run("INSERT INTO cases(id,customer_name,customer_phone,customer_lang,status,created_at,updated_at,complaint_text,incident_date,source,meta) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
           (cid, customer_name or "Customer", phone or "", lang or "en", "received", t, t, complaint_text or "", incident_date or None, source, json.dumps(meta or {})))
    db.audit(cid, "customer" if source == "portal" else "analyst", "case_created", f"Case opened via {source}")
    if complaint_text and complaint_text.strip():
        add_complaint_text(cid, complaint_text, actor="customer" if source == "portal" else "analyst")
    return cid

def get_case(cid):
    return db.one("SELECT * FROM cases WHERE id=?", (cid,))

def set_status(cid, status):
    db.run("UPDATE cases SET status=?, updated_at=? WHERE id=?", (status, db.now(), cid))

def _next_ref(cid):
    n = db.one("SELECT COUNT(*) c FROM evidence WHERE case_id=?", (cid,))["c"]
    return f"E{n + 1}"

def _load_evidence(cid):
    rows = db.q("SELECT * FROM evidence WHERE case_id=? ORDER BY id", (cid,))
    for r in rows:
        r["extracted"] = json.loads(r["extracted"] or "{}")
    return rows

def add_complaint_text(cid, text, actor="analyst", filename="typed-complaint.txt", kind="complaint_text", status_note="text"):
    text = safety.redact_secrets(text.strip())
    ex = extraction.extract_complaint(text)
    ex["text"] = text
    existing = db.one("SELECT * FROM evidence WHERE case_id=? AND kind='complaint_text' AND filename='typed-complaint.txt'", (cid,)) if filename == "typed-complaint.txt" else None
    if existing:
        ex["_ref"] = existing["ref"]
        db.run("UPDATE evidence SET extracted=? WHERE id=?", (json.dumps(ex), existing["id"]))
    else:
        ref = _next_ref(cid)
        ex["_ref"] = ref
        db.run("INSERT INTO evidence(case_id,ref,kind,filename,path,extracted,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
               (cid, ref, kind, filename, "", json.dumps(ex), "processed", db.now()))
    db.run("UPDATE cases SET complaint_text=?, updated_at=? WHERE id=?", (text, db.now(), cid))
    db.audit(cid, actor, "complaint_added", f"Complaint {status_note} processed ({ex.get('mode')})")

def ingest_file(cid, filename, content: bytes, actor="analyst", manual_transcript=None):
    ext = Path(filename).suffix.lower()
    d = UPLOAD_DIR / cid
    d.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w.\-]", "_", filename)
    path = d / safe
    i = 1
    while path.exists():
        path = d / f"{path.stem.split('__')[0]}__{i}{path.suffix}"
        i += 1
    path.write_bytes(content)
    # sidecar transcripts for demo audio are uploaded as .txt next to audio; treat plain .txt as a typed complaint
    if ext == ".csv":
        rows = extraction.parse_csv_bytes(content)
        ref = _next_ref(cid)
        existing = {r["txn_id"] for r in db.q("SELECT txn_id FROM transactions WHERE case_id=?", (cid,))}
        added = 0
        for r in rows:
            if r["txn_id"] in existing:
                continue
            db.run("INSERT INTO transactions(case_id,txn_id,ts,amount,direction,payee_vpa,payee_name,channel,status,balance_after,source_ref,raw) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (cid, r["txn_id"], r["ts"], r["amount"], r["direction"], r["payee_vpa"], r["payee_name"], r["channel"], r["status"], r["balance_after"], ref, r["raw"]))
            added += 1
        db.run("INSERT INTO evidence(case_id,ref,kind,filename,path,extracted,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
               (cid, ref, "csv", path.name, str(path), json.dumps({"rows": len(rows), "added": added, "debits": sum(1 for r in rows if r["direction"] == "debit")}), "processed", db.now()))
        db.audit(cid, actor, "csv_ingested", f"{path.name}: {added} rows added")
        return ref
    if ext in IMG:
        ex = extraction.extract_image(path)
        ref = _next_ref(cid)
        db.run("INSERT INTO evidence(case_id,ref,kind,filename,path,extracted,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
               (cid, ref, "sms" if ex.get("doc_type") == "sms" else "screenshot", path.name, str(path), json.dumps(ex), "processed" if ex.get("mode") != "unavailable" else "needs_review", db.now()))
        db.audit(cid, actor, "image_ingested", f"{path.name}: {ex.get('doc_type')} via {ex.get('mode')}")
        return ref
    if ext in AUD:
        text, mode = extraction.transcribe_audio(path, manual_transcript)
        ref = _next_ref(cid)
        if text:
            ex = extraction.extract_complaint(safety.redact_secrets(text))
            ex["text"] = safety.redact_secrets(text)
        else:
            ex = {"summary": "Voice note could not be transcribed.", "events": [], "missing_details": [], "text": "", "mode": mode, "needs_transcript": True}
        ex["transcription"] = mode
        ex["_ref"] = ref
        db.run("INSERT INTO evidence(case_id,ref,kind,filename,path,extracted,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
               (cid, ref, "voice", path.name, str(path), json.dumps(ex), "processed" if text else "needs_review", db.now()))
        if text:
            db.run("UPDATE cases SET complaint_text=? WHERE id=? AND (complaint_text IS NULL OR complaint_text='')", (ex["text"], cid))
        db.audit(cid, actor, "voice_ingested", f"{path.name}: transcription {mode}")
        return ref
    if ext in (".txt", ".md"):
        add_complaint_text(cid, content.decode("utf-8", "replace"), actor=actor, filename=path.name)
        return None
    raise ValueError(f"Unsupported file type '{ext}'. Use CSV, PNG/JPG, audio (wav/mp3/m4a/webm) or TXT.")

def set_voice_transcript(cid, ref, transcript):
    ev = db.one("SELECT * FROM evidence WHERE case_id=? AND ref=?", (cid, ref))
    if not ev:
        raise ValueError("evidence not found")
    ex = extraction.extract_complaint(safety.redact_secrets(transcript))
    ex.update({"text": safety.redact_secrets(transcript), "_ref": ref, "transcription": "manual"})
    db.run("UPDATE evidence SET extracted=?, status='processed' WHERE id=?", (json.dumps(ex), ev["id"]))
    db.audit(cid, "analyst", "transcript_entered", f"Manual transcript for {ref}")

# ---------------------------------------------------------------- analysis
def get_rules_config():
    cfg = db.kv_get("rules_config")
    base = rules_mod.default_config()
    if not cfg:
        return base
    saved = {r["id"]: r for r in cfg.get("rules", [])}
    for r in base["rules"]:
        if r["id"] in saved:
            s = saved[r["id"]]
            r["enabled"], r["weight"] = bool(s.get("enabled", r["enabled"])), s.get("weight", r["weight"])
            r["params"].update({k: v for k, v in (s.get("params") or {}).items() if k in r["params"]})
    base["bands"].update(cfg.get("bands", {}))
    for k in ("reconcile_time_tolerance_sec", "reconcile_amount_tolerance", "analysis_window_days"):
        if k in cfg:
            base[k] = cfg[k]
    return base

def _fp(d):
    key = d["type"] + "|" + "|".join(sorted(f"{v['source']}:{v['field']}:{v['value']}" for v in d["values"]))
    return hashlib.md5(key.encode()).hexdigest()[:12]

def _complaint_of(evidence):
    comp = [e for e in evidence if e["kind"] in ("voice", "complaint_text") and e["extracted"].get("text") is not None and (e["extracted"].get("text") or e["extracted"].get("summary"))]
    if not comp:
        return None
    e = comp[-1] if len(comp) == 1 else next((x for x in comp if x["kind"] == "voice"), comp[-1])
    c = dict(e["extracted"])
    c["_ref"] = e["ref"]
    return c

def analyze(cid, actor="system"):
    t0 = time.time()
    case = get_case(cid)
    txns = db.q("SELECT * FROM transactions WHERE case_id=? ORDER BY ts", (cid,))
    evidence = _load_evidence(cid)
    complaint = _complaint_of(evidence)
    cfg = get_rules_config()
    sms_events = [{"ref": e["ref"], "ts": e["extracted"]["timestamp"]} for e in evidence
                  if e["extracted"].get("doc_type") == "sms" and e["extracted"].get("timestamp") and e["extracted"].get("mentions_otp")]
    risk = rules_mod.evaluate(txns, complaint, cfg, case.get("incident_date"), sms_events)
    # Incident group = debits flagged by 2+ independent transaction rules (corroborated), falling back to any flagged debit
    hit_count = {}
    for t in risk["triggered"]:
        if t["rule_id"] not in ("R8_REPORTED_SOCIAL_ENG", "R9_OTP_TO_DEBIT"):
            for i in t["txn_ids"]:
                hit_count[i] = hit_count.get(i, 0) + 1
    rule_inc = {i for i, n in hit_count.items() if n >= 2} or set(hit_count)
    matches0, _ = rec.match_evidence(txns, evidence, cfg["reconcile_time_tolerance_sec"])
    incident = sorted(rule_inc | set(matches0.values()))
    discs, matches, how = rec.reconcile(txns, evidence, complaint, incident, cfg["reconcile_time_tolerance_sec"], cfg["reconcile_amount_tolerance"])
    for d in discs:
        d["fp"] = _fp(d)
    events = tl.build(txns, evidence, complaint, incident, matches, case.get("incident_date"))
    data = {"risk": risk, "incident_txn_ids": incident, "discrepancies": discs, "timeline": events, "matches": matches, "match_basis": how,
            "processing_seconds": round(time.time() - t0, 2), "ai_mode": "nexus" if nexus_enabled() else "offline-demo", "analyzed_at": db.now(), "rules_snapshot": cfg}
    db.run("INSERT INTO analysis(case_id,data,updated_at) VALUES(?,?,?) ON CONFLICT(case_id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at", (cid, json.dumps(data), db.now()))
    db.kv_set(f"report:{cid}", None)
    if case["status"] in ("received", "analysis_ready", "pending_review"):
        set_status(cid, "analysis_ready")
    db.audit(cid, actor, "analysis_run", f"{len(incident)} incident txns, {len(discs)} discrepancies, risk {risk['score']} ({risk['band']})")
    return data

def get_analysis(cid):
    r = db.one("SELECT data FROM analysis WHERE case_id=?", (cid,))
    if not r:
        return None
    a = json.loads(r["data"])
    acks = {x["disc_id"]: x for x in db.q("SELECT * FROM acks WHERE case_id=? ORDER BY id", (cid,))}
    for d in a["discrepancies"]:
        k = acks.get(d["fp"])
        if k:
            d["status"], d["analyst_note"], d["acknowledged_by"], d["acknowledged_at"] = "acknowledged", k["note"], k["analyst"], k["ts"]
    return a

def ack_discrepancy(cid, did, note, analyst):
    a = get_analysis(cid)
    d = next((x for x in a["discrepancies"] if x["id"] == did), None)
    if not d:
        raise ValueError("discrepancy not found")
    if not note.strip():
        raise ValueError("A note is required to acknowledge a discrepancy")
    db.run("INSERT INTO acks(case_id,disc_id,note,analyst,ts) VALUES(?,?,?,?,?)", (cid, d["fp"], note.strip(), analyst, db.now()))
    db.audit(cid, analyst, "discrepancy_acknowledged", f"{did} ({d['type']}): {note.strip()[:160]} - values left unchanged")

def generate_report(cid, actor="system"):
    case = get_case(cid)
    a = get_analysis(cid) or analyze(cid)
    evidence = _load_evidence(cid)
    txns = db.q("SELECT * FROM transactions WHERE case_id=?", (cid,))
    r = rep.build_report(case, evidence, txns, a)
    db.kv_set(f"report:{cid}", r)
    if case["status"] in ("received", "analysis_ready", "pending_review"):
        set_status(cid, "pending_review")
    db.audit(cid, actor, "report_generated", f"{len(r['sentences'])} evidence-linked sentences, {r['blocked_claims']} blocked, source: {r['narrative_source']}")
    return r

def get_report(cid):
    return db.kv_get(f"report:{cid}")

DECISIONS = {"approve": "approved", "escalate": "escalated", "request_info": "more_info_needed", "close": "closed"}

def record_review(cid, analyst, decision, note):
    if decision not in DECISIONS:
        raise ValueError("Unknown decision")
    if not note.strip():
        raise ValueError("A decision note is required")
    a = get_analysis(cid)
    if not a or not get_report(cid):
        raise ValueError("Generate the report before recording a decision")
    open_d = [d for d in a["discrepancies"] if d["type"] != "MISSING_INFO" and d["status"] == "open"]
    if decision == "approve" and open_d:
        raise ValueError(f"{len(open_d)} discrepancy(ies) are still unacknowledged ({', '.join(d['id'] for d in open_d)}). Record an analyst note on each before approving.")
    db.run("INSERT INTO reviews(case_id,ts,analyst,decision,note) VALUES(?,?,?,?,?)", (cid, db.now(), analyst, decision, note.strip()))
    set_status(cid, DECISIONS[decision])
    if decision == "approve":
        rpt = get_report(cid)
        rpt["status"] = f"APPROVED by {analyst} on {db.now().replace('T', ' ')}"
        db.kv_set(f"report:{cid}", rpt)
    db.audit(cid, analyst, f"decision:{decision}", note.strip()[:200])

# ---------------------------------------------------------------- customer updates
UPDATE_TEXT = {
    "en": {
        "under_review": "We have received your complaint {ref} and a fraud analyst is reviewing the details you shared. We will update you here once the review has progressed.",
        "more_info_needed": "A fraud analyst has reviewed your complaint {ref} and needs a little more information to continue. Please contact the bank through its official helpline or branch and share the details requested. Never share your OTP, PIN or password with anyone, including bank staff.",
        "escalated": "Your complaint {ref} has been passed to a specialist team for further review. We will update you here when there is more to share. Please do not share your OTP, PIN or password with anyone.",
        "approved": "A fraud analyst has completed the review of the information for complaint {ref}. We will contact you through the bank's official channels about next steps. Please do not share your OTP, PIN or password with anyone.",
        "closed": "Your complaint {ref} has been reviewed by an analyst and the case is now closed in our system. If you have new information, please contact the bank through its official channels and quote this reference.",
    },
    "hi": {
        "under_review": "हमें आपकी शिकायत {ref} मिल गई है और एक फ्रॉड विश्लेषक आपके दिए गए विवरण की समीक्षा कर रहा है। समीक्षा आगे बढ़ने पर हम आपको यहीं अपडेट देंगे।",
        "more_info_needed": "फ्रॉड विश्लेषक ने आपकी शिकायत {ref} की समीक्षा की है और आगे बढ़ने के लिए कुछ और जानकारी चाहिए। कृपया बैंक की आधिकारिक हेल्पलाइन या शाखा से संपर्क करके मांगी गई जानकारी दें। अपना OTP, PIN या पासवर्ड किसी के साथ, बैंक कर्मचारियों के साथ भी, साझा न करें।",
        "escalated": "आपकी शिकायत {ref} आगे की समीक्षा के लिए विशेषज्ञ टीम को भेजी गई है। जब भी कोई नई जानकारी होगी, हम आपको यहीं बताएंगे। कृपया अपना OTP, PIN या पासवर्ड किसी के साथ साझा न करें।",
        "approved": "फ्रॉड विश्लेषक ने शिकायत {ref} की जानकारी की समीक्षा पूरी कर ली है। अगले कदमों के बारे में हम बैंक के आधिकारिक माध्यमों से आपसे संपर्क करेंगे। कृपया अपना OTP, PIN या पासवर्ड किसी के साथ साझा न करें।",
        "closed": "आपकी शिकायत {ref} की समीक्षा विश्लेषक द्वारा की जा चुकी है और हमारे सिस्टम में यह केस अब बंद है। यदि आपके पास नई जानकारी हो, तो कृपया इस संदर्भ संख्या के साथ बैंक के आधिकारिक माध्यमों से संपर्क करें।",
    },
    "pa": {
        "under_review": "ਸਾਨੂੰ ਤੁਹਾਡੀ ਸ਼ਿਕਾਇਤ {ref} ਮਿਲ ਗਈ ਹੈ ਅਤੇ ਇੱਕ ਫਰਾਡ ਵਿਸ਼ਲੇਸ਼ਕ ਤੁਹਾਡੇ ਦਿੱਤੇ ਵੇਰਵਿਆਂ ਦੀ ਸਮੀਖਿਆ ਕਰ ਰਿਹਾ ਹੈ। ਸਮੀਖਿਆ ਅੱਗੇ ਵਧਣ 'ਤੇ ਅਸੀਂ ਤੁਹਾਨੂੰ ਇੱਥੇ ਹੀ ਅੱਪਡੇਟ ਦੇਵਾਂਗੇ।",
        "more_info_needed": "ਫਰਾਡ ਵਿਸ਼ਲੇਸ਼ਕ ਨੇ ਤੁਹਾਡੀ ਸ਼ਿਕਾਇਤ {ref} ਦੀ ਸਮੀਖਿਆ ਕੀਤੀ ਹੈ ਅਤੇ ਅੱਗੇ ਵਧਣ ਲਈ ਕੁਝ ਹੋਰ ਜਾਣਕਾਰੀ ਚਾਹੀਦੀ ਹੈ। ਕਿਰਪਾ ਕਰਕੇ ਬੈਂਕ ਦੀ ਅਧਿਕਾਰਤ ਹੈਲਪਲਾਈਨ ਜਾਂ ਸ਼ਾਖਾ ਨਾਲ ਸੰਪਰਕ ਕਰਕੇ ਮੰਗੀ ਗਈ ਜਾਣਕਾਰੀ ਦਿਓ। ਆਪਣਾ OTP, PIN ਜਾਂ ਪਾਸਵਰਡ ਕਿਸੇ ਨਾਲ, ਬੈਂਕ ਸਟਾਫ਼ ਨਾਲ ਵੀ, ਸਾਂਝਾ ਨਾ ਕਰੋ।",
        "escalated": "ਤੁਹਾਡੀ ਸ਼ਿਕਾਇਤ {ref} ਹੋਰ ਸਮੀਖਿਆ ਲਈ ਮਾਹਿਰ ਟੀਮ ਨੂੰ ਭੇਜੀ ਗਈ ਹੈ। ਜਦੋਂ ਵੀ ਕੋਈ ਨਵੀਂ ਜਾਣਕਾਰੀ ਹੋਵੇਗੀ, ਅਸੀਂ ਤੁਹਾਨੂੰ ਇੱਥੇ ਦੱਸਾਂਗੇ। ਕਿਰਪਾ ਕਰਕੇ ਆਪਣਾ OTP, PIN ਜਾਂ ਪਾਸਵਰਡ ਕਿਸੇ ਨਾਲ ਸਾਂਝਾ ਨਾ ਕਰੋ।",
        "approved": "ਫਰਾਡ ਵਿਸ਼ਲੇਸ਼ਕ ਨੇ ਸ਼ਿਕਾਇਤ {ref} ਦੀ ਜਾਣਕਾਰੀ ਦੀ ਸਮੀਖਿਆ ਪੂਰੀ ਕਰ ਲਈ ਹੈ। ਅਗਲੇ ਕਦਮਾਂ ਬਾਰੇ ਅਸੀਂ ਬੈਂਕ ਦੇ ਅਧਿਕਾਰਤ ਸਾਧਨਾਂ ਰਾਹੀਂ ਤੁਹਾਡੇ ਨਾਲ ਸੰਪਰਕ ਕਰਾਂਗੇ। ਕਿਰਪਾ ਕਰਕੇ ਆਪਣਾ OTP, PIN ਜਾਂ ਪਾਸਵਰਡ ਕਿਸੇ ਨਾਲ ਸਾਂਝਾ ਨਾ ਕਰੋ।",
        "closed": "ਤੁਹਾਡੀ ਸ਼ਿਕਾਇਤ {ref} ਦੀ ਵਿਸ਼ਲੇਸ਼ਕ ਵੱਲੋਂ ਸਮੀਖਿਆ ਹੋ ਚੁੱਕੀ ਹੈ ਅਤੇ ਸਾਡੇ ਸਿਸਟਮ ਵਿੱਚ ਇਹ ਕੇਸ ਹੁਣ ਬੰਦ ਹੈ। ਜੇ ਤੁਹਾਡੇ ਕੋਲ ਨਵੀਂ ਜਾਣਕਾਰੀ ਹੋਵੇ, ਤਾਂ ਕਿਰਪਾ ਕਰਕੇ ਇਸ ਹਵਾਲਾ ਨੰਬਰ ਨਾਲ ਬੈਂਕ ਦੇ ਅਧਿਕਾਰਤ ਸਾਧਨਾਂ ਨਾਲ ਸੰਪਰਕ ਕਰੋ।",
    },
}
LANG_LABEL = {"en": "English", "hi": "हिन्दी", "pa": "ਪੰਜਾਬੀ"}

def draft_update(cid, lang):
    case = get_case(cid)
    key = case["status"] if case["status"] in UPDATE_TEXT["en"] else "under_review"
    lang = lang if lang in UPDATE_TEXT else "en"
    text = UPDATE_TEXT[lang][key].format(ref=cid)
    return {"lang": lang, "text": text, "status_key": key}

def publish_update(cid, lang, text, analyst):
    case = get_case(cid)
    if case["status"] not in ("approved", "escalated", "more_info_needed", "closed"):
        raise ValueError("Record an analyst decision first - customer updates are only published after analyst approval")
    v = safety.violations(text)
    if v:
        raise ValueError("Update blocked by safety guardrails: " + "; ".join(f"{w} (“{m}”)" for w, m in v))
    db.run("INSERT INTO updates(case_id,ts,lang,text,status,approved_by) VALUES(?,?,?,?,?,?)", (cid, db.now(), lang, text, case["status"], analyst))
    db.audit(cid, analyst, "customer_update_published", f"{lang}: {text[:120]}")

def latest_update(cid):
    return db.one("SELECT * FROM updates WHERE case_id=? ORDER BY id DESC LIMIT 1", (cid,))

def update_audio(cid, upd_id=None):
    u = db.one("SELECT * FROM updates WHERE id=?", (upd_id,)) if upd_id else latest_update(cid)
    if not u:
        raise ValueError("No approved update to read out")
    data, mime = nexus.tts(u["text"])
    return data, mime

# ---------------------------------------------------------------- evaluation (Measure section of the brief)
def evaluate_case(cid):
    case = get_case(cid)
    meta = json.loads(case["meta"] or "{}")
    a, rpt = get_analysis(cid), get_report(cid)
    if not a:
        return None
    ref = meta.get("reference")
    out = {"has_reference": bool(ref)}
    ev_txn = [e for e in a["timeline"] if e["kind"] == "transaction" and e.get("flagged")]
    got_ids = [e["txn_id"] for e in ev_txn]
    if ref:
        want = ref["ordered_txn_ids"]
        recall = len([i for i in want if i in got_ids]) / len(want)
        order_ok = [i for i in got_ids if i in want] == want
        t_exact = sum(1 for e in ev_txn if e["txn_id"] in ref["times"] and e["ts"] == ref["times"][e["txn_id"]]) / len(want)
        out["timeline"] = {"reference_events": len(want), "recall": round(recall, 3), "order_correct": order_ok, "timestamp_exact": round(t_exact, 3),
                           "accuracy": round(100 * (0.5 * recall + 0.3 * (1 if order_ok else 0) + 0.2 * t_exact), 1)}
        exp = set(ref.get("expected_discrepancy_types", []))
        found = {d["type"] for d in a["discrepancies"]}
        out["discrepancy_recall"] = {"expected": sorted(exp), "found": sorted(exp & found), "missed": sorted(exp - found),
                                     "recall": round(len(exp & found) / len(exp), 3) if exp else 1.0}
    checks = []
    comp_present = any(e["kind"] in ("voice", "complaint_text") for e in _load_evidence(cid))
    checks.append(("Bank records present", bool(db.one("SELECT 1 x FROM transactions WHERE case_id=? LIMIT 1", (cid,)))))
    checks.append(("Complaint extracted", comp_present))
    checks.append(("Every incident transaction on the timeline", all(i in got_ids for i in a["incident_txn_ids"])))
    checks.append(("Risk rules shown with explanations", all(t["explanation"] for t in a["risk"]["triggered"])))
    if rpt:
        non_missing = [d for d in a["discrepancies"] if d["type"] != "MISSING_INFO"]
        checks.append(("Report generated", True))
        checks.append(("Every narrative sentence cites a source", all(s["refs"] for s in rpt["sentences"])))
        checks.append(("Every triggered rule appears in report", len(rpt["risk"]["triggered"]) == len(a["risk"]["triggered"])))
        checks.append(("Discrepancies kept visible in report", all(d["id"] in rpt["discrepancy_ids"] for d in non_missing)))
    else:
        checks.append(("Report generated", False))
    out["completeness"] = {"checks": [{"name": n, "ok": ok} for n, ok in checks], "score": round(100 * sum(ok for _, ok in checks) / len(checks), 1)}
    out["unsupported_claims"] = {"published": sum(1 for s in (rpt or {"sentences": []})["sentences"] if not s["refs"] or safety.violations(s["text"])),
                                 "blocked_before_publishing": (rpt or {}).get("blocked_claims", 0)}
    out["processing_seconds"] = a["processing_seconds"]
    out["time_note"] = "Potential reduction in analyst investigation time: manual consolidation of CSV rows, screenshots and the complaint typically takes tens of minutes per case; here the first-pass timeline, rules and draft report appear in seconds, leaving the analyst to review rather than assemble. (Described, not benchmarked.)"
    return out

# ---------------------------------------------------------------- demo loader
def load_demo(n):
    folder = SAMPLE_DIR / f"case{n}"
    mf = folder / "manifest.json"
    if not mf.exists():
        raise ValueError("Sample data not found. Run: python sample_data/generate_samples.py")
    m = json.loads(mf.read_text(encoding="utf-8"))
    cid = create_case(m["customer_name"], m["phone"], m.get("lang", "en"), "", m.get("incident_date"), "analyst", {"reference": m.get("reference"), "demo": n})
    for f in m["files"]:
        p = folder / f
        ingest_file(cid, f, p.read_bytes(), actor="analyst")
    analyze(cid)
    return cid


def edit_evidence_values(cid, ref, vals, analyst):
    """Analyst correction / manual entry of what a screenshot shows. The original reading is kept for the audit trail."""
    ev = db.one("SELECT * FROM evidence WHERE case_id=? AND ref=?", (cid, ref))
    if not ev or ev["kind"] not in ("screenshot", "sms"):
        raise ValueError("Only screenshot or SMS evidence can be edited")
    x = json.loads(ev["extracted"] or "{}")
    orig = x.get("original_extracted") or {k: v for k, v in x.items() if k != "original_extracted"}
    new = dict(x)
    for k in ("amount", "timestamp", "payee_vpa", "payee_name", "txn_ref", "doc_type", "sender", "message_text"):
        if k in vals:
            v = (vals[k] or "").strip()
            if k == "amount":
                new[k] = extraction.to_float(v) if v else None
            elif k == "timestamp":
                if v and not extraction.parse_ts(v):
                    raise ValueError("Time not understood. Use a format like 2026-11-16 14:41:05")
                new[k] = extraction.parse_ts(v) if v else None
            elif k == "payee_vpa":
                new[k] = v.lower() or None
            elif k == "message_text":
                new[k] = safety.redact_secrets(v) or None
            else:
                new[k] = v or None
    if new.get("doc_type") == "sms" and new.get("message_text"):
        new["mentions_otp"] = "otp" in new["message_text"].lower()
    new.update({"mode": "manual (analyst)", "original_extracted": orig, "edited_by": analyst, "needs_manual_review": False, "notes": ""})
    kind = "sms" if new.get("doc_type") == "sms" else "screenshot"
    db.run("UPDATE evidence SET extracted=?, kind=?, status='processed' WHERE id=?", (json.dumps(new), kind, ev["id"]))
    db.audit(cid, analyst, "evidence_values_edited", f"{ref}: analyst entered values manually (original reading kept)")
