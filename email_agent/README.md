# Email Auto-Draft Agent

An AI-powered background agent that scans your Gmail inbox every 6 hours, classifies emails, drafts professional replies, and delivers a summarized digest — all saved to your Drafts folder for review before sending.

## What It Does

Every 6 hours (configurable), the agent:

| Email Type | Action |
|---|---|
| **Needs a response** | Drafts a sharp, professional reply → saves to Gmail Drafts |
| **Informative** (FYI, reports, updates) | Summarizes → compiles into a single **Digest Draft** |
| **Irrelevant** (spam, promotions) | Skipped silently |

You simply open your **Drafts folder**, review the pre-written replies, adjust if needed, and hit Send.

---

## Setup

### 1. Install dependencies

```bash
cd email_agent
pip install -r requirements.txt
```

### 2. Configure your environment

```bash
cp .env.example .env
# Edit .env with your values
```

Required values in `.env`:
- `ANTHROPIC_API_KEY` — get from [console.anthropic.com](https://console.anthropic.com)
- `YOUR_NAME`, `YOUR_ROLE`, `YOUR_ORGANIZATION` — used to personalize draft replies

### 3. Set up Gmail access (one-time)

**a. Create Google Cloud credentials:**

1. Go to [console.cloud.google.com](https://console.cloud.google.com)
2. Create a new project (or select existing)
3. Go to **APIs & Services → Library** → enable **Gmail API**
4. Go to **APIs & Services → Credentials**
5. Click **Create Credentials → OAuth 2.0 Client IDs**
6. Application type: **Desktop App**
7. Download the JSON → save as `credentials.json` in the `email_agent/` folder

**b. Authorize the agent:**

```bash
python setup_gmail.py
```

A browser window will open. Log in and grant Gmail permissions. A `token.json` file will be created — this stores your access credentials.

### 4. Run the agent

**Single scan (test it):**
```bash
python main.py --once
```

**Continuous daemon (every 6 hours):**
```bash
python main.py
```

**Keep it running in the background:**
```bash
# Linux/macOS — using nohup
nohup python main.py > /dev/null 2>&1 &

# Or with screen
screen -S email_agent
python main.py
# Detach: Ctrl+A then D

# Or set up a cron job (runs every 6 hours)
# crontab -e
# 0 */6 * * * cd /path/to/email_agent && python main.py --once
```

---

## How to Use the Drafts

After each scan:

1. Open **Gmail → Drafts**
2. **Reply drafts** — one per email that needed a response. Each is pre-addressed and threaded. Review, edit if needed, send.
3. **Digest draft** — subject starts with `[EMAIL AGENT DIGEST]`. Contains summaries of all informative emails, grouped and highlighted. Read once, delete when done.

---

## Configuration

All settings are in `.env`:

| Variable | Default | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | **Required.** Your Anthropic API key |
| `YOUR_NAME` | — | Your name (used in email sign-offs) |
| `YOUR_ROLE` | `Senior Program Manager, Ops Excellence` | Your role (shapes draft tone) |
| `YOUR_ORGANIZATION` | — | Your company name |
| `SCAN_INTERVAL_HOURS` | `6` | How often to scan (hours) |
| `MAX_EMAILS_PER_SCAN` | `50` | Max emails per cycle |
| `GMAIL_CREDENTIALS_FILE` | `credentials.json` | Path to Google OAuth credentials |
| `GMAIL_TOKEN_FILE` | `token.json` | Path to saved OAuth token |

---

## Project Structure

```
email_agent/
├── main.py           # Entry point & scheduler
├── email_client.py   # Gmail API integration (read/draft)
├── ai_processor.py   # Claude API (classify/draft/summarize)
├── state_manager.py  # Tracks processed emails (no duplicates)
├── config.py         # Configuration loader
├── setup_gmail.py    # One-time OAuth setup script
├── requirements.txt  # Python dependencies
└── .env.example      # Environment variable template
```

---

## Logs

The agent logs to both console and `email_agent.log`:

```
2024-01-15 09:00:01 [INFO] Starting email scan cycle...
2024-01-15 09:00:02 [INFO] Found 23 unread emails, 18 new (unprocessed).
2024-01-15 09:00:03 [INFO] Processing: 'Q4 OKR Review — Input needed by Friday' | From: john.doe@company.com
2024-01-15 09:00:04 [INFO]   → Category: NEEDS_RESPONSE | Requesting input/decision before deadline
2024-01-15 09:00:06 [INFO]   → Generating draft reply...
2024-01-15 09:00:08 [INFO]   ✓ Draft saved (ID: r1234567890)
...
2024-01-15 09:00:45 [INFO] Scan cycle complete.
2024-01-15 09:00:45 [INFO]   • Emails processed    : 18
2024-01-15 09:00:45 [INFO]   • Drafts created      : 7
2024-01-15 09:00:45 [INFO]   • Informative emails  : 8
2024-01-15 09:00:45 [INFO]   • Irrelevant/skipped  : 3
2024-01-15 09:00:45 [INFO]   • Digest draft        : ✓ saved to your Drafts folder
```

---

## Security Notes

- `credentials.json` and `token.json` give access to your Gmail — **never commit these to git**.
- The agent only reads inbox emails and creates drafts. It does **not** auto-send anything.
- Processed email IDs are stored locally in `processed_emails.json` (no email content is persisted).
- Add these to `.gitignore`: `credentials.json`, `token.json`, `processed_emails.json`, `.env`
