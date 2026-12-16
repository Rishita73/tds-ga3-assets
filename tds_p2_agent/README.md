# TDS 2026-09 Project 2 Agent

A 24/7 Telethon userbot that monitors the `TDS IITM` Telegram bot while you sleep.

## What it does
- **Polls `/games`** on a configurable interval (default: every 15 minutes).
- **Detects new questions/games** as soon as they appear, logs them to `tds_p2_agent/agent.log`, clicks `Open <game>` to capture the prompt, and alerts your **Saved Messages** (`me`) in Telegram.
- **Auto-solves `/test_agent`** challenges (`git hash-object` without a trailing newline) and sends `/test_agent HASH` automatically.

## Setup
1. Go to [my.telegram.org](https://my.telegram.org), log in, and open **API development tools** to get your `api_id` and `api_hash`.
2. Copy `.env.example` to `.env`:
   ```powershell
   Copy-Item tds_p2_agent\.env.example tds_p2_agent\.env
   ```
3. Fill in `TG_API_ID` and `TG_API_HASH` in `tds_p2_agent/.env`.
4. Run the agent:
   ```powershell
   python -m tds_p2_agent.agent
   ```
   On the first run, Telethon will prompt for your phone number and Telegram login code. It saves `tds_p2_agent/tds_session.session` so subsequent runs start unattended.
5. Verify it works by sending `/test_agent` in the `TDS IITM` chat — the agent should automatically reply with `/test_agent HASH`.
