"""Telegram bot in WEBHOOK mode (ideal for Render free / sleepy hosts).

Instead of long-polling (which needs an always-on process), Telegram POSTs each
update to /telegram/webhook. That inbound request wakes the service and the
update is processed on the spot — so the bot responds even after the host has
been asleep. No Updater / polling loop is created.

Env vars:
  TELEGRAM_BOT_TOKEN or BOT_TOKEN   the full BotFather token (required)
  TELEGRAM_CHAT_ID                  default chat for /send_alert
  TELEGRAM_WEBHOOK_SECRET           optional shared secret (recommended)
  WEBHOOK_BASE_URL                  public base URL; on Render, RENDER_EXTERNAL_URL
                                    is used automatically if this is unset.
"""

from fastapi import APIRouter, FastAPI, Request, HTTPException
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, ContextTypes, filters
from handlers.start_handler import start
from handlers.history_handler import handle_history
from handlers.last5_handler import handle_last5
from handlers.profit_handler import handle_profit
from handlers.wins_handler import handle_wins
from handlers.summary_handler import handle_summary
from handlers.admin_handler import handle_admin
from handlers.create_signal_handler import handle_create_signal
from handlers.edge_handler import (
    handle_edge, handle_bias, handle_setup, handle_calendar,
)
import os

router = APIRouter()

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN")
WEBHOOK_PATH = "/telegram/webhook"
# On Render, RENDER_EXTERNAL_URL is injected automatically (e.g. https://app.onrender.com).
WEBHOOK_BASE_URL = os.getenv("WEBHOOK_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL")
WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
# Pin the bot to ONE service: with two Render services on the same bot token, each boot used to
# re-point Telegram at itself (the bot then answered from whichever booted last, with that
# service's settings and database). Set this to the main service's URL on every service.
PINNED_WEBHOOK = (os.getenv("TELEGRAM_WEBHOOK_URL") or "").rstrip("/")


def webhook_target() -> str | None:
    if PINNED_WEBHOOK:
        return PINNED_WEBHOOK if PINNED_WEBHOOK.endswith(WEBHOOK_PATH) else PINNED_WEBHOOK + WEBHOOK_PATH
    return (WEBHOOK_BASE_URL.rstrip("/") + WEBHOOK_PATH) if WEBHOOK_BASE_URL else None

application = None
if BOT_TOKEN:
    # updater(None): no polling loop — we feed updates in via the webhook route.
    application = ApplicationBuilder().token(BOT_TOKEN).updater(None).build()
    from handlers import hub_handler as hub
    for _name, _fn in hub.HANDLERS.items():                 # the hub: every read on the current system
        application.add_handler(CommandHandler(_name, _fn))
    application.add_handler(CommandHandler("admin", handle_admin))
    application.add_handler(CommandHandler("create_signal", handle_create_signal))
    application.add_handler(CommandHandler("bias", handle_bias))
    application.add_handler(CommandHandler("setup", handle_setup))

    from telegram.ext import PreCheckoutQueryHandler
    application.add_handler(PreCheckoutQueryHandler(hub.precheckout))                    # Stars: confirm order
    application.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, hub.paid_msg))    # Stars: activate
    application.add_handler(MessageHandler(filters.Document.ALL, hub.document_msg))     # CME PDFs / zip
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, hub.text_msg))   # FF calendar paste
    application.add_handler(MessageHandler(filters.COMMAND, hub.unknown_cmd), group=1)    # glued args / unknown
else:
    print("[telegram] TELEGRAM_BOT_TOKEN/BOT_TOKEN not set — bot disabled")


async def may_claim_webhook(bot, url: str) -> bool:
    """A second Render service on the same bot token used to grab the webhook on every deploy,
    so owner commands were answered by a server without OWNER_CHAT_ID ("not set on this
    server"). Rule: a pinned URL is always registered (it is the main one); otherwise only a
    server that HAS OWNER_CHAT_ID may take the webhook away from a different URL."""
    if PINNED_WEBHOOK or os.getenv("OWNER_CHAT_ID", "").strip():
        return True
    try:
        info = await bot.get_webhook_info()
    except Exception:
        return True
    return not info.url or info.url == url


async def register_webhook(bot, url: str, tries: int = 4) -> str:
    """Point Telegram at ``url`` — skipped when it already does (each redeploy used to call
    set_webhook and trip Telegram's flood control); RetryAfter is waited out and retried."""
    import asyncio
    from telegram.error import RetryAfter
    try:
        info = await bot.get_webhook_info()
        if info.url == url and not info.last_error_message:     # same target, deliveries working
            return "already set"
    except Exception:
        pass
    kwargs = {"url": url, "drop_pending_updates": False,         # keep messages queued while we woke
              "allowed_updates": Update.ALL_TYPES}
    if WEBHOOK_SECRET:
        kwargs["secret_token"] = WEBHOOK_SECRET
    for i in range(tries):
        try:
            await bot.set_webhook(**kwargs)
            return "registered"
        except RetryAfter as e:
            wait = float(getattr(e, "retry_after", 1) or 1)
            wait = wait.total_seconds() if hasattr(wait, "total_seconds") else wait
            await asyncio.sleep(min(60.0, wait + 1 + i))
    return "failed (flood control)"


async def _start_and_register_webhook():
    if application is None:
        return
    try:
        await application.initialize()
        await application.start()
    except Exception as e:
        print(f"❌ Telegram bot start failed: {e}")
        return
    url = webhook_target()
    if url and not await may_claim_webhook(application.bot, url):
        url = None
        print("[telegram] another service owns this bot's webhook and this one has no OWNER_CHAT_ID — "
              "not taking it over (set TELEGRAM_WEBHOOK_URL to the main URL, or suspend this service)")
    elif url:
        try:
            print(f"🤖 Telegram webhook {await register_webhook(application.bot, url)}: {url}")
        except Exception as e:
            print(f"❌ Telegram webhook setup failed: {e}")
    else:
        print("[telegram] WEBHOOK_BASE_URL/RENDER_EXTERNAL_URL not set — "
              "webhook NOT registered (set it so Telegram can reach the bot)")
    try:                                                 # owner ids: env → DB, or DB → this server
        from handlers.hub_handler import sync_owner_ids
        await sync_owner_ids()
    except Exception as e:
        print(f"[telegram] owner ids: {e}")
    try:                                                 # refresh the command menu (old list is cached)
        from handlers.hub_handler import register_menu
        await register_menu(application.bot)
    except Exception as e:
        print(f"[telegram] command menu not updated: {e}")


_owner_sync = {"t": 0.0}


async def bot_startup():
    """Register the Telegram webhook (called from main's lifespan handler)."""
    if application is not None:
        await _start_and_register_webhook()


async def bot_shutdown():
    """Tear the bot down (called from main's lifespan handler)."""
    if application is None:
        return
    try:
        await application.bot.delete_webhook()
        await application.stop()
        await application.shutdown()
        print("✅ Telegram bot stopped")
    except Exception as e:
        print(f"❌ Error stopping bot: {e}")


def register_bot(app: FastAPI):
    """Backward-compat shim. Startup/shutdown are now driven by main.py's lifespan
    context (on_event is deprecated); kept so existing callers don't break."""
    return None


@router.post(WEBHOOK_PATH)
async def telegram_webhook(request: Request):
    """Receive an update from Telegram and process it."""
    if application is None:
        raise HTTPException(status_code=503, detail="bot not configured")
    # Verify Telegram's secret-token header if a secret is configured.
    if WEBHOOK_SECRET and request.headers.get("X-Telegram-Bot-Api-Secret-Token") != WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="invalid secret token")
    try:
        data = await request.json()
    except Exception:
        data = None
    if not data:
        return {"ok": True, "skipped": "empty update"}
    update = Update.de_json(data, application.bot)
    if update is None:
        return {"ok": True, "skipped": "unparseable update"}
    try:                                     # no OWNER_CHAT_ID here → re-read the saved ids (≤ once a minute)
        from handlers import hub_handler as hub
        import time as _t
        if not hub.owner_ids() and _t.time() - _owner_sync["t"] > 60:
            _owner_sync["t"] = _t.time()
            await hub.sync_owner_ids()
    except Exception:
        pass
    try:
        await application.process_update(update)
    except Exception as e:
        print(f"[telegram] process_update failed: {e}")
        return {"ok": True, "error": str(e)}
    return {"ok": True}


@router.post("/send_alert")
async def send_alert(message: dict):
    if application is None:
        return {"status": "No bot configured"}
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not chat_id:
        return {"status": "No chat_id configured"}
    try:
        await application.bot.send_message(chat_id=chat_id, text=message["message"])
        return {"status": "Alert sent"}
    except Exception as e:
        return {"status": "Failed", "error": str(e)}
