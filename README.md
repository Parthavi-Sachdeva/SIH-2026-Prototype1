# Privacy-preserving exam integrity prototype

A localhost-only proof of concept for offline examination monitoring. It uses Flask-rendered HTML/CSS/JavaScript, Flask/Python, OpenCV, and SQLite. It retains no frames and writes only encrypted, explainable event records to a local database.

## Run

```powershell
cd C:\Users\bhavy\Documents\Codex\2026-08-15\files-mentioned-by-the-user-screenshot\outputs\exam-integrity-prototype
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000` in a browser and select **Start local monitor**. Camera index `0` is normally the built-in webcam.

## What it detects in this prototype

- More than one face-shaped region in a single view.
- Unusually high whole-frame movement.

Both are low-confidence cues, never evidence of misconduct. A human proctor must review context and determine any response.

## Privacy properties

- No facial recognition, embeddings, names, seat roster, or identification.
- Frames are processed only in RAM; the program does not save, stream, or transmit video/audio.
- The event database holds timestamp, event type, confidence, and a plain-language explanation only.
- Event explanations are encrypted locally with a device key. The app binds to `127.0.0.1`, not the network.
- Proctors can monitor and review alerts; only admins can delete alerts or read the audit API.
- The audit log records sign-ins, monitoring actions, and deletions. Events automatically expire after 14 days (set `RETENTION_DAYS` to change it).

## Prototype accounts

- `proctor` / `change-me-proctor`
- `admin` / `change-me-admin`

Set `EXAM_PROCTOR_PASSWORD` and `EXAM_ADMIN_PASSWORD` before first launch to override these. Do not use the defaults outside a demo.

## Suggested next work

1. Add on-device pose/object models only after a privacy and bias review.
2. Encrypt the local database and introduce an exam-specific retention period.
3. Add authorized-review roles, consent/notice screens, and tamper-evident audit logging.
4. Test false-positive rates across classroom layouts before any real deployment.

## Design and evaluation documents

- `ARCHITECTURE.md` — browser privacy boundary, signal rules, and event contract.
- `TESTING.md` — live-demo, latency, and false-positive test plan.
- `PRIVACY.md` — data minimisation and DPDP Act 2023 implementation considerations.
- `DEPLOYMENT.md` — Render deployment and PowerPoint-link instructions.
