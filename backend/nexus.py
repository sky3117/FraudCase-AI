"""Thin client for the Nexus AI Platform (OpenAI-compatible routes by default).

ALL AI inference in this project goes through this file. No other AI vendor is called anywhere.
If NEXUS_API_KEY is empty the app runs in offline demo mode (callers fall back to rule-based logic).
"""
import base64
import json
import mimetypes
import re
import httpx
from .config import NEXUS, nexus_enabled

class NexusError(Exception):
    pass

def _headers():
    return {"Authorization": f"Bearer {NEXUS['api_key']}"}

def _url(path):
    return NEXUS["base_url"] + (path if path.startswith("/") else "/" + path)

def chat(model, messages, temperature=0.1, max_tokens=1800, json_mode=False, timeout=90):
    if not nexus_enabled():
        raise NexusError("Nexus not configured")
    body = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    try:
        r = httpx.post(_url(NEXUS["chat_path"]), json=body, headers=_headers(), timeout=timeout)
        if r.status_code >= 400 and json_mode:  # some models reject response_format - retry plain
            body.pop("response_format", None)
            r = httpx.post(_url(NEXUS["chat_path"]), json=body, headers=_headers(), timeout=timeout)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
    except Exception as e:  # noqa
        raise NexusError(f"chat failed ({model}): {e}")

def parse_json(text):
    """Extract the first JSON object/array from a model response."""
    if text is None:
        raise NexusError("empty response")
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    try:
        return json.loads(t)
    except Exception:
        m = re.search(r"(\{.*\}|\[.*\])", t, re.S)
        if m:
            try:
                return json.loads(m.group(1))
            except Exception:
                pass
    raise NexusError("model did not return valid JSON")

def chat_json(model, system, user, **kw):
    out = chat(model, [{"role": "system", "content": system}, {"role": "user", "content": user}], json_mode=True, **kw)
    return parse_json(out)

def vision_json(path, system, user, model=None):
    mime = mimetypes.guess_type(str(path))[0] or "image/png"
    b64 = base64.b64encode(open(path, "rb").read()).decode()
    msgs = [
        {"role": "system", "content": system},
        {"role": "user", "content": [
            {"type": "text", "text": user},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]},
    ]
    return parse_json(chat(model or NEXUS["vision_model"], msgs, json_mode=True))

def transcribe(path):
    if not nexus_enabled():
        raise NexusError("Nexus not configured")
    try:
        with open(path, "rb") as f:
            r = httpx.post(_url(NEXUS["stt_path"]), headers=_headers(),
                           data={"model": NEXUS["stt_model"]},
                           files={"file": (str(path).split("/")[-1], f, mimetypes.guess_type(str(path))[0] or "audio/webm")},
                           timeout=180)
        r.raise_for_status()
        j = r.json()
        return j.get("text") or j.get("transcript") or ""
    except Exception as e:  # noqa
        raise NexusError(f"transcription failed: {e}")

def tts(text, voice=None):
    """Return (bytes, mime) of synthesized speech from the Nexus TTS model."""
    if not nexus_enabled():
        raise NexusError("Nexus not configured")
    try:
        r = httpx.post(_url(NEXUS["tts_path"]), headers=_headers(), timeout=120,
                       json={"model": NEXUS["tts_model"], "input": text, "voice": voice or NEXUS["tts_voice"]})
        r.raise_for_status()
        return r.content, r.headers.get("content-type", "audio/mpeg")
    except Exception as e:  # noqa
        raise NexusError(f"tts failed: {e}")

def test_all():
    """Ping every configured model so the team can verify compatibility (problem statement requires this)."""
    results = []
    if not nexus_enabled():
        return [{"name": "Nexus connection", "ok": False, "detail": "NEXUS_BASE_URL / NEXUS_API_KEY not set - running in offline demo mode"}]
    for name, key in (("Vision / OCR", "vision_model"), ("Extraction", "extract_model"),
                      ("Reconciliation", "reconcile_model"), ("Report writer", "report_model")):
        try:
            out = chat(NEXUS[key], [{"role": "user", "content": "Reply with the single word: ready"}], max_tokens=20, timeout=40)
            results.append({"name": name, "model": NEXUS[key], "ok": True, "detail": (out or "").strip()[:60]})
        except Exception as e:  # noqa
            results.append({"name": name, "model": NEXUS[key], "ok": False, "detail": str(e)[:160]})
    try:
        data, mime = tts("Test", None)
        results.append({"name": "Text to speech", "model": NEXUS["tts_model"], "ok": len(data) > 100, "detail": f"{len(data)} bytes {mime}"})
    except Exception as e:  # noqa
        results.append({"name": "Text to speech", "model": NEXUS["tts_model"], "ok": False, "detail": str(e)[:160]})
    results.append({"name": "Speech to text", "model": NEXUS["stt_model"], "ok": None, "detail": "Verified on first voice upload"})
    return results
