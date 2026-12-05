"""AI safety guardrails required by the problem statement (section 8).

The system must never: freeze accounts, execute transactions, independently determine fraud,
accuse identifiable individuals, promise refunds, or request OTP/PIN/password.
Every generated sentence is checked here before it can reach the report or a customer update.
"""
import re

# Phrases that would mean the system itself is declaring fraud / accusing / promising / acting.
BANNED_PATTERNS = [
    (r"\b(is|was|are|were|been|being|as|confirmed|proven|clearly|definitely)\s+(a\s+|an\s+)?fraud(ulent|ster|sters)?\b", "asserts fraud"),
    (r"\bfraud\s+(is\s+|was\s+|has\s+been\s+)?(confirmed|proven|established|detected)\b", "declares fraud"),
    (r"\b(fraudster|scammer|criminal|culprit|guilty|thief|accused)\b", "accuses a person"),
    (r"\bwill\s+be\s+(refunded|reimbursed|credited|reversed)\b", "promises refund"),
    (r"\b(refund|reimbursement|compensation)\s+(is\s+|will\s+be\s+)?(guaranteed|assured|approved|processed|issued)\b", "promises refund"),
    (r"\bwe\s+(guarantee|assure|promise)\b", "makes a promise"),
    (r"\b(account|card|wallet)\s+(has\s+been\s+|is\s+|was\s+|will\s+be\s+)?(frozen|blocked|suspended|deactivated)\b", "claims account action"),
    (r"\b(we\s+have\s+|we\s+will\s+|we\s+are\s+)(froze|freeze|freezing|blocked|block|reversed|reverse)\b", "claims account action"),
    (r"\b(share|send|tell|provide|give|enter|type)\s+(us\s+|me\s+)?(your\s+|the\s+)?(otp|pin|cvv|password|passcode|mpin|upi pin)\b", "requests credentials"),
]
_COMPILED = [(re.compile(p, re.I), why) for p, why in BANNED_PATTERNS]

_NEGATION_RX = re.compile(r"(never|not|n't|avoid|don't|dont|do not|without)\W+(\w+\W+){0,2}$", re.I)

def violations(text: str):
    """Return a list of (reason, matched_text) for every guardrail violation in text.

    A credential phrase is allowed when it is negated ("never share your OTP") - that is a safety warning."""
    out = []
    t = text or ""
    for rx, why in _COMPILED:
        for m in rx.finditer(t):
            if why == "requests credentials" and _NEGATION_RX.search(t[max(0, m.start() - 24):m.start()]):
                continue
            out.append((why, m.group(0)))
            break
    return out

def is_safe(text: str) -> bool:
    return not violations(text)

_OTP_RX = re.compile(r"(?i)(otp|code|pin|cvv|passcode)(\s*(is|:|-|=)?\s*)(\d{3,8})")
_BARE_OTP_RX = re.compile(r"\b\d{6}\b(?=[^\n]{0,40}(?i:valid|expires|do not share|dont share|don't share|never share))")
_CARD_RX = re.compile(r"\b(?:\d[ -]*?){13,19}\b")

def redact_secrets(text: str) -> str:
    """Mask OTP / PIN / card digits so credentials never get stored or shown."""
    if not text:
        return text
    t = _OTP_RX.sub(lambda m: f"{m.group(1)}{m.group(2)}******", text)
    t = _BARE_OTP_RX.sub("******", t)
    t = _CARD_RX.sub(lambda m: "XXXX-XXXX-XXXX-" + re.sub(r"\D", "", m.group(0))[-4:] if len(re.sub(r"\D", "", m.group(0))) >= 13 else m.group(0), t)
    return t

DISCLAIMER = ("DRAFT FOR ANALYST REVIEW. This document organises evidence and applies transparent rules. "
              "It does not determine whether fraud occurred, does not accuse any individual, and makes no "
              "commitment about refunds or account actions. All conclusions require fraud analyst review.")
