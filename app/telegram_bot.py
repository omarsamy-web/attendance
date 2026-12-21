"""
app/telegram_bot.py — NEXERA AI Telegram Bot

Connects to the Telegram Bot API via long-polling and pipes every user
message through chat_with_nexera(), the exact same AI logic that powers
the web interface.

Features
--------
- Per-user conversation history (keyed by Telegram chat_id)
- /start  → welcome message
- /clear  → wipe history for this user
- /help   → list commands
- Any text → forwarded to NEXERA, reply sent back
- "Typing..." indicator while NEXERA processes
- Runs as a daemon thread inside the Flask process (no separate server needed)

Setup
-----
1. Talk to @BotFather on Telegram → /newbot → copy the token
2. Add  TELEGRAM_BOT_TOKEN=<token>  to your .env file
3. Restart the Flask server — the bot starts automatically
"""

import logging
import threading
from collections import defaultdict

log = logging.getLogger(__name__)

# ── In-memory history store: {chat_id: [{role, content}, ...]} ──────────────
# Each user gets their own rolling conversation window.
_histories: dict[int, list[dict]] = defaultdict(list)
_MAX_HISTORY = 20   # keep the last N turns per user


def _trim(history: list) -> list:
    """Keep only the last _MAX_HISTORY messages to avoid ballooning context."""
    return history[-_MAX_HISTORY:]


# ── Message processing ────────────────────────────────────────────────────────

def process_user_message(chat_id: int, text: str, app_context) -> str:
    """
    Forward a user's message to NEXERA and return the AI reply string.
    Runs inside the Flask application context so DB queries work.

    Parameters
    ----------
    chat_id     : Telegram chat / user ID (used as history key)
    text        : The raw text the user typed
    app_context : Flask application (used for app.app_context())

    Returns
    -------
    The AI reply string.
    """
    with app_context.app_context():
        from app.nexera import chat_with_nexera, build_db_context

        history = _histories[chat_id]

        try:
            result = chat_with_nexera(
                text,
                history,
                readonly=False,
                extra_context=build_db_context(),
            )
            reply = result.get("reply", "I encountered an error — please try again.")
        except Exception as exc:
            log.exception("[Telegram] chat_with_nexera error: %s", exc)
            reply = "❌ Sorry, NEXERA ran into an internal error. Please try again."

        # Update history regardless of errors (keep user turn, skip if errored)
        _histories[chat_id] = _trim(history + [
            {"role": "user",      "content": text},
            {"role": "assistant", "content": reply},
        ])

        return reply


# ── Bot runner ────────────────────────────────────────────────────────────────

def run_bot(token: str, flask_app) -> None:
    """
    Start the Telegram bot with long-polling.
    Designed to be called in a background daemon thread.
    """
    try:
        from telegram import Update
        from telegram.ext import (
            Application,
            CommandHandler,
            MessageHandler,
            filters,
            ContextTypes,
        )
    except ImportError:
        log.error(
            "[Telegram] 'python-telegram-bot' is not installed. "
            "Run: pip install python-telegram-bot>=20.0"
        )
        return

    # ── Handlers ─────────────────────────────────────────────────────────────

    async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        name = update.effective_user.first_name or "there"
        await update.message.reply_text(
            f"👋 Hello, *{name}*! I'm *NEXERA AI* — your intelligent attendance assistant.\n\n"
            "I have full access to the live database. You can ask me:\n"
            "• Attendance statistics\n"
            "• Student performance\n"
            "• Session info & subject trends\n"
            "• …or anything else about the system!\n\n"
            "Just send me a message to get started. 🚀",
            parse_mode="Markdown",
        )

    async def help_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        await update.message.reply_text(
            "*NEXERA AI — Commands*\n\n"
            "/start — Welcome message\n"
            "/clear — Clear your conversation history\n"
            "/help  — Show this message\n\n"
            "Or just *type a question* and I'll answer it! 🧠",
            parse_mode="Markdown",
        )

    async def clear(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        _histories[chat_id] = []
        await update.message.reply_text(
            "🗑️ Conversation history cleared! Starting fresh — how can I help you?",
        )
        log.info("[Telegram] History cleared for chat_id=%s", chat_id)

    async def handle_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.message.text:
            return

        chat_id = update.effective_chat.id
        user_text = update.message.text.strip()

        log.info("[Telegram] chat_id=%s | message: %s", chat_id, user_text[:80])

        # Show "typing…" indicator while NEXERA processes
        await ctx.bot.send_chat_action(chat_id=chat_id, action="typing")

        # Run the blocking NEXERA call in a thread pool so the event loop isn't blocked
        import asyncio
        loop = asyncio.get_event_loop()
        reply = await loop.run_in_executor(
            None,
            process_user_message,
            chat_id,
            user_text,
            flask_app,
        )

        log.info("[Telegram] chat_id=%s | reply: %s", chat_id, reply[:80])

        # Telegram has a 4096-character message limit — split if necessary
        MAX_LEN = 4000
        if len(reply) <= MAX_LEN:
            await update.message.reply_text(reply)
        else:
            for i in range(0, len(reply), MAX_LEN):
                await update.message.reply_text(reply[i : i + MAX_LEN])

    async def on_error(update: object, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        log.error("[Telegram] Update %s caused error: %s", update, ctx.error)

    # ── Build application ─────────────────────────────────────────────────────

    app_bot = (
        Application.builder()
        .token(token)
        .build()
    )

    app_bot.add_handler(CommandHandler("start", start))
    app_bot.add_handler(CommandHandler("help",  help_cmd))
    app_bot.add_handler(CommandHandler("clear", clear))
    app_bot.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app_bot.add_error_handler(on_error)

    log.info("[Telegram] Bot polling started.")
    print("[Telegram] Bot is LIVE — polling for messages...")

    # run_polling blocks until stopped — fine inside a daemon thread
    app_bot.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


# ── Public entry point ────────────────────────────────────────────────────────

def start_telegram_bot(token: str, flask_app) -> threading.Thread | None:
    """
    Launch the Telegram bot in a background daemon thread.

    Returns the thread (or None if token is falsy).
    """
    if not token:
        log.warning("[Telegram] TELEGRAM_BOT_TOKEN not set — bot disabled.")
        return None

    t = threading.Thread(
        target=run_bot,
        args=(token, flask_app),
        daemon=True,       # dies when the main process exits
        name="TelegramBot",
    )
    t.start()
    return t
