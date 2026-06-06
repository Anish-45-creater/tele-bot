"""
app/telegram/client.py — Telegram Bot API integration.

Handles:
  - Sending text messages (with Markdown v2 escaping)
  - Parsing incoming webhook Update payloads
  - Extracting sender chat_id, name, and message text
"""
import re
import logging
import requests
from config.settings import settings

logger = logging.getLogger(__name__)

TG_BASE = "https://api.telegram.org/bot{token}"


def _base_url() -> str:
    return TG_BASE.format(token=settings.TELEGRAM_BOT_TOKEN)


# ─── WhatsApp-style markdown → Telegram MarkdownV2 ───────────────────────────
# The existing responder uses *bold*, _italic_ — Telegram MarkdownV2 uses the
# same syntax but requires escaping special chars.  We convert here so the
# rest of the codebase stays unchanged.

_ESCAPE_CHARS = r"\_*[]()~`>#+-=|{}.!"

def _escape_md(text: str) -> str:
    """Escape characters that Telegram MarkdownV2 treats as special."""
    return re.sub(r"([" + re.escape(_ESCAPE_CHARS) + r"])", r"\\\1", text)


def _wa_to_tg_markdown(text: str) -> str:
    """
    Convert WhatsApp-style markdown to Telegram MarkdownV2.

    WhatsApp → Telegram:
      *bold*   → *bold*      (same, but content must be escaped)
      _italic_ → _italic_    (same)
      ```code``` → `code`    (single backtick for inline)

    Strategy: parse bold/italic markers, escape content inside, rebuild.
    Simpler than a full parser — works for the structured output generated
    by responder.py.
    """
    # We'll do it in steps:
    # 1. Extract bold/italic/code spans, escape their contents, re-insert
    # 2. Escape the rest of the plain text

    parts = []
    pos = 0
    # Pattern: ```...``` | *...* | _..._
    pattern = re.compile(r"```(.*?)```|\*((?:[^*]|\n)+?)\*|_((?:[^_]|\n)+?)_", re.DOTALL)

    for m in pattern.finditer(text):
        # Escape plain text before this match
        plain = text[pos:m.start()]
        parts.append(_escape_md(plain))

        if m.group(1) is not None:           # ```code```
            parts.append("`" + _escape_md(m.group(1)) + "`")
        elif m.group(2) is not None:         # *bold*
            parts.append("*" + _escape_md(m.group(2)) + "*")
        elif m.group(3) is not None:         # _italic_
            parts.append("_" + _escape_md(m.group(3)) + "_")

        pos = m.end()

    # Remaining plain text
    parts.append(_escape_md(text[pos:]))
    return "".join(parts)


# ─── Send message ─────────────────────────────────────────────────────────────

def send_telegram_message(chat_id: str | int, text: str) -> bool:
    """
    Send a text message to a Telegram chat.

    Args:
        chat_id: Telegram chat/user ID.
        text:    Message body (WhatsApp-style markdown accepted).

    Returns:
        True on success.
    """
    if not settings.TELEGRAM_BOT_TOKEN:
        logger.error("TELEGRAM_BOT_TOKEN not configured.")
        return False

    # Split at 4096 chars (Telegram limit)
    chunks = [text[i:i + 4000] for i in range(0, len(text), 4000)]

    url = f"{_base_url()}/sendMessage"
    success = True

    for chunk in chunks:
        tg_text = _wa_to_tg_markdown(chunk)
        payload = {
            "chat_id": chat_id,
            "text": tg_text,
            "parse_mode": "MarkdownV2",
        }
        try:
            r = requests.post(url, json=payload, timeout=10)
            if not r.ok:
                # Fallback: send as plain text if markdown fails
                logger.warning("MarkdownV2 failed (%s), retrying as plain text", r.text[:120])
                r2 = requests.post(url, json={"chat_id": chat_id, "text": chunk}, timeout=10)
                r2.raise_for_status()
            logger.info("Sent Telegram message to %s (%d chars)", chat_id, len(chunk))
        except Exception as exc:
            logger.exception("Failed to send Telegram message to %s: %s", chat_id, exc)
            success = False

    return success


# ─── Parse incoming Update ────────────────────────────────────────────────────

def parse_incoming_update(payload: dict) -> list[dict]:
    """
    Parse a Telegram Update object (webhook POST body).

    Returns a list of message dicts:
    [
      {
        "from_phone": "123456789",   # Telegram user/chat ID (string, matches DB schema)
        "name": "John Doe",
        "text": "Hello",
        "message_id": 42,
        "chat_id": 123456789,
      }
    ]
    Only handles 'message' updates with text; ignores callbacks, edits, etc.
    """
    messages = []
    try:
        msg = payload.get("message") or payload.get("channel_post")
        if not msg:
            return messages

        text = (msg.get("text") or "").strip()
        if not text:
            return messages  # Skip non-text messages

        chat = msg.get("chat", {})
        sender = msg.get("from", {}) or chat  # bots in groups have no 'from'

        chat_id = chat.get("id")
        first = sender.get("first_name", "")
        last = sender.get("last_name", "")
        username = sender.get("username", "")
        full_name = f"{first} {last}".strip() or username or str(chat_id)

        messages.append({
            "from_phone": str(chat_id),      # reuse 'phone' field in DB as chat_id
            "name": full_name,
            "text": text,
            "message_id": msg.get("message_id"),
            "chat_id": chat_id,
        })
    except Exception as exc:
        logger.exception("Failed to parse Telegram update: %s", exc)

    return messages
