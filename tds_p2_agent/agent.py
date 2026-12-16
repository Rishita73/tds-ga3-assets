"""24/7 Telethon userbot for TDS 2026-09 Project 2 (`TDS IITM` bot).

Monitors `/games`, alerts Saved Messages ("me") when new questions open,
and automatically solves `/test_agent` challenges.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.custom import Message

from tds_p2_agent.solver import (
    extract_game_titles,
    find_new_games,
    solve_git_answer_task,
    solve_test_agent,
)

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional if env vars are already exported
    load_dotenv = None

BASE_DIR = Path(__file__).resolve().parent
STATE_PATH = BASE_DIR / "state.json"
LOG_PATH = BASE_DIR / "agent.log"
SESSION_PATH = BASE_DIR / "tds_session"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("tds_p2_agent")


def load_config() -> dict[str, Any]:
    """Load configuration from `tds_p2_agent/.env` and environment variables."""
    if load_dotenv is not None:
        load_dotenv(BASE_DIR / ".env")

    api_id_raw = os.environ.get("TG_API_ID", "").strip()
    api_hash = os.environ.get("TG_API_HASH", "").strip()
    if not api_id_raw or not api_hash:
        raise RuntimeError(
            "Missing TG_API_ID or TG_API_HASH. Copy tds_p2_agent/.env.example to "
            "tds_p2_agent/.env and fill in your credentials from https://my.telegram.org."
        )

    return {
        "api_id": int(api_id_raw),
        "api_hash": api_hash,
        "session_string": os.environ.get("TG_SESSION_STRING", "").strip(),
        "bot_target": os.environ.get("TDS_BOT_USERNAME", "").strip(),
        "poll_seconds": int(os.environ.get("POLL_INTERVAL_SECONDS", "900")),
        "auto_open_new": os.environ.get("AUTO_OPEN_NEW_GAMES", "true").lower() == "true",
    }


def load_state() -> dict[str, Any]:
    """Load persisted agent state from disk."""
    if not STATE_PATH.exists():
        return {"known_games": []}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        log.warning("Corrupt state.json; resetting state.")
        return {"known_games": []}


def save_state(state: dict[str, Any]) -> None:
    """Persist agent state to disk."""
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


async def resolve_tds_bot(client: TelegramClient, bot_target: str):
    """Resolve the TDS IITM bot entity by username or by scanning recent dialogs."""
    if bot_target:
        return await client.get_entity(bot_target)

    async for dialog in client.iter_dialogs(limit=100):
        entity = dialog.entity
        if getattr(entity, "bot", False) and "tds iitm" in (dialog.name or "").lower():
            log.info("Auto-detected bot dialog: %s (@%s)", dialog.name, getattr(entity, "username", ""))
            return entity

    raise RuntimeError(
        "Could not find a 'TDS IITM' bot in your recent dialogs. "
        "Set TDS_BOT_USERNAME in tds_p2_agent/.env."
    )


def get_button_labels(message: Message) -> list[str]:
    """Flatten inline keyboard button texts from a Telethon message."""
    if not message.buttons:
        return []
    return [btn.text for row in message.buttons for btn in row if getattr(btn, "text", None)]


async def click_button_by_text(message: Message, target_text: str) -> bool:
    """Click the first inline button whose text matches `target_text`."""
    if not message.buttons:
        return False
    for row in message.buttons:
        for btn in row:
            if (btn.text or "").strip() == target_text:
                await btn.click()
                return True
    return False


async def notify_me(client: TelegramClient, text: str) -> None:
    """Send an alert to Saved Messages ('me')."""
    try:
        await client.send_message("me", text)
    except Exception as exc:  # pragma: no cover - network/Telegram runtime error
        log.warning("Failed to send Saved Messages notification: %s", exc)


async def handle_bot_message(
    client: TelegramClient,
    message: Message,
    state: dict[str, Any],
    auto_open_new: bool,
) -> None:
    """Process a new or edited message from the TDS IITM bot."""
    text = message.raw_text or ""
    log.info("Bot message (%s): %s", message.id, text.replace("\n", " | ")[:200])

    # 1. Auto-solve /test_agent and /answer <slug> HASH git challenges (only recent messages)
    answered_ids = state.setdefault("answered_ids", [])
    is_recent = True
    if message.date is not None:
        msg_dt = message.date if message.date.tzinfo else message.date.replace(tzinfo=timezone.utc)
        is_recent = (datetime.now(timezone.utc) - msg_dt) <= timedelta(hours=2)

    reply_cmd = solve_test_agent(text)
    if reply_cmd and is_recent and message.id not in answered_ids:
        log.info("Detected /test_agent challenge -> sending %s", reply_cmd)
        await client.send_message(message.chat_id, reply_cmd)
        answered_ids.append(message.id)
        save_state(state)
        await notify_me(client, f"[TDS Agent] Auto-solved /test_agent:\n{reply_cmd}")
        return

    answer_cmd = solve_git_answer_task(text)
    if answer_cmd and is_recent and message.id not in answered_ids:
        log.info("Detected git /answer challenge -> replying %s", answer_cmd)
        await client.send_message(message.chat_id, answer_cmd, reply_to=message.id)
        answered_ids.append(message.id)
        save_state(state)
        await notify_me(client, f"[TDS Agent] Auto-solved git task:\n{answer_cmd}\n\nPrompt:\n{text[:1000]}")
        return

    # 2. Forward any standalone /answer prompt to Saved Messages for visibility
    if is_recent and "/answer " in text and "TDS 2026-09 Project 2" not in text:
        notified_ids = state.setdefault("notified_ids", [])
        if message.id not in notified_ids:
            notified_ids.append(message.id)
            save_state(state)
            await notify_me(client, f"[TDS Agent] Question prompt received:\n\n{text[:1500]}")

    # 3. Check inline buttons for new games/questions
    labels = get_button_labels(message)
    titles = extract_game_titles(labels)
    if titles:
        known = state.get("known_games", [])
        new_games = find_new_games(known, titles)
        if new_games:
            state["known_games"] = list(dict.fromkeys([*known, *titles]))
            save_state(state)
            alert = (
                f"[TDS Agent] New Project 2 item(s) detected: {', '.join(new_games)}\n\n"
                f"{text[:1500]}"
            )
            log.info("New games detected: %s", new_games)
            await notify_me(client, alert)

            if auto_open_new:
                for game in new_games:
                    clicked = await click_button_by_text(message, f"Open {game}")
                    if clicked:
                        log.info("Clicked 'Open %s' to capture prompt.", game)
                        await asyncio.sleep(2)


async def poll_games_loop(
    client: TelegramClient,
    bot_entity,
    poll_seconds: int,
) -> None:
    """Periodically send /games to the TDS IITM bot."""
    while True:
        try:
            log.info("Polling /games...")
            await client.send_message(bot_entity, "/games")
        except Exception as exc:  # pragma: no cover - network/Telegram runtime error
            log.warning("Error polling /games: %s", exc)
        await asyncio.sleep(poll_seconds)


def build_client(cfg: dict[str, Any]) -> TelegramClient:
    """Create a TelegramClient using TG_SESSION_STRING if provided, else local session file."""
    session: Any = StringSession(cfg["session_string"]) if cfg["session_string"] else str(SESSION_PATH)
    return TelegramClient(
        session,
        cfg["api_id"],
        cfg["api_hash"],
        connection_retries=10,
        retry_delay=5,
        auto_reconnect=True,
    )


async def run_poll_once(cfg: dict[str, Any], state: dict[str, Any]) -> None:
    """Single-shot mode for cron/GitHub Actions: check recent messages, poll /games, and exit."""
    client = build_client(cfg)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise RuntimeError(
                "Telegram session is not authorized. Set a valid TG_SESSION_STRING secret."
            )
        bot_entity = await resolve_tds_bot(client, cfg["bot_target"])

        # Check recent bot messages for any odd-hour prompts sent between cron runs
        recent = await client.get_messages(bot_entity, limit=10)
        for msg in reversed(recent):
            if msg.out is False:
                await handle_bot_message(client, msg, state, cfg["auto_open_new"])

        # Poll /games and process the response
        log.info("Polling /games (once)...")
        sent = await client.send_message(bot_entity, "/games")
        await asyncio.sleep(3)
        after = await client.get_messages(bot_entity, limit=5)
        for msg in reversed(after):
            if msg.out is False and msg.id > sent.id:
                await handle_bot_message(client, msg, state, cfg["auto_open_new"])
    finally:
        await client.disconnect()


async def run_once(cfg: dict[str, Any], state: dict[str, Any]) -> None:
    """Connect to Telegram, register handlers, and run until disconnected."""
    client = build_client(cfg)
    await client.start()

    bot_entity = await resolve_tds_bot(client, cfg["bot_target"])

    @client.on(events.NewMessage(from_users=bot_entity))
    async def on_new_message(event: events.NewMessage.Event) -> None:
        await handle_bot_message(client, event.message, state, cfg["auto_open_new"])

    @client.on(events.MessageEdited(from_users=bot_entity))
    async def on_edited_message(event: events.MessageEdited.Event) -> None:
        await handle_bot_message(client, event.message, state, cfg["auto_open_new"])

    log.info(
        "TDS P2 Agent started. Polling every %ss. Auto-open new games: %s",
        cfg["poll_seconds"],
        cfg["auto_open_new"],
    )

    poll_task = asyncio.create_task(poll_games_loop(client, bot_entity, cfg["poll_seconds"]))
    try:
        await client.run_until_disconnected()
    finally:
        poll_task.cancel()
        await client.disconnect()


async def main(once: bool = False) -> None:
    cfg = load_config()
    state = load_state()

    if once:
        await run_poll_once(cfg, state)
        return

    backoff = 5
    while True:
        try:
            await run_once(cfg, state)
            backoff = 5
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Agent connection loop error: %s. Reconnecting in %ss...", exc, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TDS 2026-09 Project 2 Agent")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one check+poll cycle and exit (for cron / GitHub Actions).",
    )
    args = parser.parse_args()
    asyncio.run(main(once=args.once))
