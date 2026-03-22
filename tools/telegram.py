"""APEX-1 Telegram Tool — audit log messaging."""

import os
import requests
import logging
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

logger = logging.getLogger("apex")


def send_telegram(message: str) -> dict:
    """
    Send a message to the APEX-1 Telegram channel.

    This is an audit log and monitoring tool — NOT an approval gate.
    Claude sends messages to inform, not to request permission.
    Trades are placed before the Telegram message, not after.

    Use for: session briefs, trade confirmations, position updates,
             daily P&L reports, evolution summaries, risk events.
    """
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        logger.warning("Telegram credentials not configured")
        return {"status": "error", "error": "Telegram not configured"}

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }

    try:
        resp = requests.post(url, json=payload, timeout=10)
        resp.raise_for_status()
        return {"status": "sent", "message_id": resp.json().get("result", {}).get("message_id")}
    except requests.exceptions.RequestException as e:
        logger.error(f"Telegram send failed: {e}")
        return {"status": "error", "error": str(e)}
