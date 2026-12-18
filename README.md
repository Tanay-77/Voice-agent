# Khata Voice Agent

A Hindi/Hinglish voice assistant for a stationery and print shop owner to log daily *hisab* from an Android phone and send an end-of-day summary to Telegram.

## What it does

- **Voice ledger (`hisab.json`):** Logs daily `stock`, `counters` (print counts), `sales` (Cash/UPI), `udhaar`, `jama`, and `pending_jobs` for tomorrow.
- **Safe confirmation flow:** Never saves directly. Every entry goes through `propose_entries` → spoken read-back → owner says yes → `confirm_entries`.
- **Customer matching & cross-day balances:** Matches names against `customers.json`, asks before guessing close matches, and answers *"kitna udhaar baki hai?"* across past dates via `get_customer_balance`.
- **Daily summary + Telegram:** Computes totals, top pending balances, low-stock items (using `STOCK_THRESHOLDS` in `ledger.py`), and copy-ready Hinglish reminders for the top 2 customers, then sends one message via the Telegram Bot API.
- **Mobile-first web UI (`web/`):** One-screen Next.js PWA with a large Start/Stop button, live agent state, last 2 transcript lines, Screen Wake Lock, and automatic LiveKit room token generation.

## Stack

- **Agent:** Python, LiveKit Agents (`livekit-agents`), Sarvam AI (`saaras:v4` STT, `bulbul:v4-flash` TTS), Google Gemini (`gemini-3.1-flash-lite`)
- **Frontend:** Next.js (App Router, TypeScript, Tailwind CSS), `livekit-client`, `livekit-server-sdk`
- **Notifications:** Telegram Bot API (`urllib.request`)

## Quick start

### 1. Python voice agent

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
```

Fill in `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `SARVAM_API_KEY`, `GOOGLE_API_KEY`, and optionally `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`, then run:

```powershell
.venv\Scripts\python.exe agent.py dev
```

### 2. Next.js web app

```powershell
cd web
npm install
copy .env.local.example .env.local
```

Fill in `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET` in `web/.env.local`, then run:

```powershell
npm run dev
```

Open `http://localhost:3000` on your laptop, or deploy `web/` to Vercel (with Root Directory set to `web`) for HTTPS mic access on an Android phone.

## Tests

```powershell
.venv\Scripts\python.exe -m unittest ledger_test.py -v
```

## Project files

- `agent.py` — LiveKit voice pipeline, system prompt, and function tools
- `ledger.py` — Daily `hisab.json` storage, customer matching, balance lookups, and summary math
- `telegram.py` — Plain HTTP Telegram Bot API sender
- `ledger_test.py` — Unit tests for propose/confirm/cancel, stock floor, fuzzy names, balances, and summary math
- `customers.json` — List of regular customer names for matching
- `web/` — Single-screen Next.js mobile frontend and `/api/token` route
