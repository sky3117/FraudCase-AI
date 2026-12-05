# One-page write-up outline (export to PDF)

- **Problem:** manual fraud investigation gives incomplete timelines, overlooked discrepancies and unsupported allegations.
- **Solution:** FraudCase consolidates CSV, screenshots, SMS and voice complaints; rebuilds a timeline; applies transparent rules; keeps contradictions visible; drafts an evidence-linked report; analyst decides; customer gets approved updates in text and audio.
- **How AI is used (Nexus only):** vision model reads screenshots, whisper transcribes voice, extraction model structures the complaint, reconciliation model gives a second opinion, report model drafts the narrative, TTS voices customer updates.
- **What is not AI:** timeline merge, fraud-risk rules and approval gating are deterministic code, so every flag can be explained.
- **Safety:** never declares fraud, accuses, promises refunds, freezes accounts or asks for credentials. Output guard blocks unsupported or unsafe sentences. Analyst approval is mandatory.
- **Results:** run the Evaluation tab on the sample cases (timeline accuracy, evidence completeness, unsupported claims, contradiction recall). Describe the potential reduction in analyst time.
- **Stack:** FastAPI, SQLite, static JS frontend. Repo, deployed link, demo video, LinkedIn post URLs go here.
