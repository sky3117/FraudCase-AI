# FraudCase

AI-powered digital payment fraud investigation and case reporting assistant (Problem Statement 9, BFSI).

FraudCase gives a fraud analyst one place to bring together a transaction CSV, payment screenshots, SMS images and a customer's complaint (typed or voice). It rebuilds the incident timeline, applies transparent configurable risk rules, surfaces contradictions without resolving them, and drafts an evidence-linked report. The analyst makes every decision. The customer sees only simple status updates the analyst has approved, in text and audio.

## Run it (3 commands)

Needs Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

Open http://localhost:8000

Shortcuts: `./run.sh` (Mac/Linux) or `run.bat` (Windows) do the same thing.

The first start generates the sample data automatically. On the dashboard click **Load the four sample cases** and everything works straight away, with no API key.

## Connect Nexus AI

All AI inference goes through the Nexus AI Platform only. No other AI vendor is called anywhere in the code (`backend/nexus.py` is the single client).

1. Copy `.env.example` to `.env`
2. Fill in `NEXUS_BASE_URL` and `NEXUS_API_KEY`
3. Restart `python run.py`
4. Open **Nexus AI & safety** in the sidebar and press **Test every model**

| Stage | Env variable | Suggested model |
|---|---|---|
| Screenshot / SMS reading | `NEXUS_VISION_MODEL` | gemini-3.1-flash-lite-image |
| Voice complaint to text | `NEXUS_STT_MODEL` | whisper-1 |
| Complaint extraction | `NEXUS_EXTRACT_MODEL` | gpt-5-nano |
| Evidence reconciliation (second opinion) | `NEXUS_RECONCILE_MODEL` | claude-haiku-5-5 |
| Report narrative | `NEXUS_REPORT_MODEL` | mistral-7b-instruct |
| Customer update audio | `NEXUS_TTS_MODEL` | polly-standard |

Models are recommendations. Change the names in `.env` to anything your Nexus account exposes. Requests use OpenAI-style routes (`/chat/completions`, `/audio/transcriptions`, `/audio/speech`). If Nexus uses different paths, change `NEXUS_CHAT_PATH`, `NEXUS_STT_PATH` and `NEXUS_TTS_PATH`. If a Nexus call fails, the app falls back to rule-based logic for that step and says so on screen.

**Offline demo mode** (no key): the sample screenshots carry their own ground truth in PNG metadata, complaints are read by a rule-based extractor, and customer audio uses the browser voice. This is only so the project always runs. With a real key, screenshots are read by the vision model.

## What it does (mapped to the brief)

| Brief requirement | Where |
|---|---|
| Multimodal intake: CSV, screenshots, SMS images, voice | New case page, in-browser voice recorder, `backend/extraction.py` |
| Transaction timeline | Case, Timeline tab, `backend/timeline.py` |
| Evidence reconciliation without auto-resolving | Case, Discrepancies tab, `backend/reconcile.py` |
| Configurable rule-based risk | Risk rules page, `backend/rules.py` (8 rules, every one explained) |
| Evidence-linked report with source references | Case, Report tab, `backend/report.py`, printable export |
| Analyst review and customer updates in text and audio | Review and update tab, Customer portal |
| Optional: cross-case patterns | Cross-case patterns page |
| Human in the loop for unreadable screenshots | Evidence tab: enter or correct what an image shows (original reading kept in the audit trail) |
| Show the guardrails working | Nexus AI & safety page, "Try the guardrails" |
| Optional: multilingual customer updates | English, Hindi, Punjabi |
| Measure: timeline accuracy, completeness, unsupported claims | Case, Evaluation tab |

## Rules shipped (all configurable on the Risk rules page)

New payee, repeated debits in a short window, single amount over a threshold, cumulative amount in a window, far above the customer's usual spend, unusual hours (off by default), balance drained, customer-reported social engineering, and **debit soon after an OTP SMS** (links the SMS image's timestamp to the bank record). Rules judge the most recent days of the statement; earlier rows are the customer's baseline.

## Tests

```bash
pip install pytest
pytest -q
```

17 tests cover the guardrails, OTP masking, date parsing, CSV handling, the rules, the sample cases end to end, the approval gate, report sourcing, the customer portal and cross-case patterns.

## Safety constraints (section 8 of the brief)

Enforced in code, not just in prompts (`backend/safety.py`, `backend/pipeline.py`):

- Never declares fraud, accuses individuals or promises refunds: every report sentence and every customer update is scanned. Violations are blocked, and the report shows how many sentences were blocked.
- Never freezes accounts or moves money: there is no code path for it. Suggested actions are advisory wording only.
- Never asks for OTP, PIN or password: OTP digits in SMS images and complaints are masked before storage, and customer updates only ever warn against sharing them.
- Contradictory evidence stays visible: discrepancies hold every competing value with its source. The analyst can add a note, but values are never overwritten or merged.
- Analyst review required: approval is blocked until each contradiction has an analyst note. Customer updates can only be published after a recorded decision.
- Every AI sentence must cite sources that exist (`E#` for evidence, `T:<id>` for a CSV row) and every number in it must appear in the facts, or it is dropped.

## Project layout

```
backend/        FastAPI app (main.py), rules, timeline, reconcile, report, safety, Nexus client
frontend/       Static HTML, CSS and JS (no build step)
sample_data/    4 synthetic cases: CSV, mock screenshots, complaints. generate_samples.py rebuilds them
docs/           Demo script and write-up outline
data/           SQLite database and uploads (created at runtime, git-ignored)
```

## Data

All data is synthetic. Names, UPI IDs and account numbers are fictional and masked. The four sample cases:

1. Meera Sharma: the brief's scenario (KYC call, OTP shared, ₹48,000 in three UPI debits within six minutes to a new payee). Evidence agrees.
2. Arjun Verma: screenshots contradict the bank record on amount, time and payee name, and the complaint disagrees on total, count and payee.
3. Neha Gupta: two debits to the same payee as case 1, which triggers a cross-case pattern.
4. Karan Mehta: one unrecognised debit, a low indicator score.

Customer portal lookups: use the case reference plus the last 4 digits of the phone (case 1 is 4821, case 2 is 0551, case 3 is 0904, case 4 is 0120).

## Deploy

Docker:

```bash
docker compose up --build
```

Or on any host that runs Python (Render, Railway, an EC2 box): build command `pip install -r requirements.txt`, start command `python run.py`, and set `NEXUS_BASE_URL`, `NEXUS_API_KEY` and `PORT` as environment variables. The SQLite file lives in `data/`, so attach a persistent disk if you need it to survive restarts.

## Tech

FastAPI, SQLite, httpx, Pillow, plain JavaScript. API docs are served at `/docs`.
