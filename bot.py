"""
Trade Relay Telegram Bot — Single File Edition
Deploy on Railway: set BOT_TOKEN and CHAT_ID as environment variables.
"""

import os
import json
import logging
import asyncio
from datetime import datetime, timezone
from aiohttp import web
from telegram import Update, Bot
from telegram.ext import Application, CommandHandler, ContextTypes

# ── Config (set these in Railway → Variables) ─────────────────────────────────
BOT_TOKEN    = os.environ.get("BOT_TOKEN", "")
CHAT_ID      = os.environ.get("CHAT_ID", "")
WEBHOOK_PORT = int(os.environ.get("PORT", 8080))  # Railway sets PORT automatically

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(format="%(asctime)s | %(levelname)s | %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

# ── In-memory trade log ───────────────────────────────────────────────────────
trade_log: list[dict] = []

# ── Global bot app reference ──────────────────────────────────────────────────
_app: Application | None = None


# ═════════════════════════════════════════════════════════════════════════════
# TRADE FORMATTING
# ═════════════════════════════════════════════════════════════════════════════

def format_trade(trade: dict) -> str:
    action = trade.get("action", "UNKNOWN").upper()
    symbol = trade.get("symbol", "UNKNOWN").upper()
    qty    = trade.get("quantity", "")
    price  = trade.get("price", "")
    sl     = trade.get("stop_loss", trade.get("sl", ""))
    tp     = trade.get("take_profit", trade.get("tp", ""))
    source = trade.get("source", "Unknown")
    note   = trade.get("note", "")

    emoji = "🟢" if action in ("BUY", "LONG") else "🔴" if action in ("SELL", "SHORT", "SELL SHORT") else "⚪"
    ts    = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = [f"{emoji} *{action} {symbol}*", f"🕐 `{ts}`"]
    if qty:    lines.append(f"📦 Qty: `{qty}`")
    if price:  lines.append(f"💲 Price: `{price}`")
    if sl:     lines.append(f"🛑 Stop Loss: `{sl}`")
    if tp:     lines.append(f"🎯 Take Profit: `{tp}`")
    lines.append(f"📡 Source: `{source}`")
    if note:   lines.append(f"📝 {note}")

    return "\n".join(lines)


def parse_manual_trade(raw: str) -> dict | None:
    """Parse: BUY ES 1 @ 5250.25 SL 5240 TP 5270"""
    tokens = raw.upper().split()
    if len(tokens) < 2:
        return None
    trade = {"action": tokens[0], "symbol": tokens[1]}
    i = 2
    while i < len(tokens):
        tok = tokens[i]
        if tok == "@" and i + 1 < len(tokens):
            trade["price"] = tokens[i + 1]; i += 2
        elif tok in ("SL", "STOP", "STOPLOSS") and i + 1 < len(tokens):
            trade["stop_loss"] = tokens[i + 1]; i += 2
        elif tok in ("TP", "TARGET", "TAKEPROFIT") and i + 1 < len(tokens):
            trade["take_profit"] = tokens[i + 1]; i += 2
        else:
            try:
                float(tok)
                if "quantity" not in trade:
                    trade["quantity"] = tok
            except ValueError:
                pass
            i += 1
    return trade


async def relay_trade(trade: dict) -> None:
    """Send trade alert to Telegram."""
    if not _app or not CHAT_ID:
        logger.warning("Bot not ready or CHAT_ID not set.")
        return
    trade_log.append({**trade, "timestamp": datetime.now(timezone.utc).isoformat()})
    try:
        await _app.bot.send_message(chat_id=CHAT_ID, text=format_trade(trade), parse_mode="Markdown")
        logger.info(f"Relayed: {trade.get('action')} {trade.get('symbol')}")
    except Exception as e:
        logger.error(f"Send failed: {e}")


# ═════════════════════════════════════════════════════════════════════════════
# TELEGRAM COMMANDS
# ═════════════════════════════════════════════════════════════════════════════

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    await update.message.reply_text(
        f"📊 *Trade Relay Bot Online*\n\n"
        f"Your Chat ID: `{chat_id}`\n\n"
        f"*Commands:*\n"
        f"/trade BUY ES 1 @ 5250 — log a trade\n"
        f"/history — last 10 trades\n"
        f"/status — bot status\n"
        f"/help — webhook setup info",
        parse_mode="Markdown",
    )


async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📖 *Webhook Format*\n\n"
        "POST JSON to your Railway URL:\n"
        "`https://your-app.railway.app/trade`\n\n"
        "*Required fields:*\n"
        "`action` — BUY / SELL\n"
        "`symbol` — ES / NQ / MES etc.\n\n"
        "*Optional fields:*\n"
        "`quantity`, `price`, `stop_loss`, `take_profit`, `source`, `note`\n\n"
        "*TradingView alert message:*\n"
        "```\n"
        '{"action":"{{strategy.order.action}}",'
        '"symbol":"{{ticker}}",'
        '"price":{{close}},'
        '"quantity":{{strategy.order.contracts}},'
        '"source":"TradingView"}\n'
        "```",
        parse_mode="Markdown",
    )


async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"✅ *Bot Online*\n\n"
        f"💬 Chat ID: `{update.effective_chat.id}`\n"
        f"📈 Trades this session: `{len(trade_log)}`\n"
        f"🌐 Webhook: `/trade` endpoint active",
        parse_mode="Markdown",
    )


async def cmd_trade(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.message.reply_text(
            "Usage: `/trade BUY ES 1 @ 5250.25`\n"
            "With stops: `/trade SELL NQ 2 @ 18500 SL 18450 TP 18600`",
            parse_mode="Markdown",
        )
        return
    parsed = parse_manual_trade(" ".join(ctx.args))
    if not parsed:
        await update.message.reply_text("❌ Couldn't parse that. Try: `/trade BUY ES 1 @ 5250`", parse_mode="Markdown")
        return
    parsed["source"] = "Manual"
    await relay_trade(parsed)
    await update.message.reply_text("✅ Trade logged!", parse_mode="Markdown")


async def cmd_history(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not trade_log:
        await update.message.reply_text("No trades this session yet.")
        return
    lines = ["📋 *Recent Trades*\n"]
    for t in trade_log[-10:]:
        ts  = t.get("timestamp", "")[:16].replace("T", " ")
        act = t.get("action", "?")
        sym = t.get("symbol", "?")
        qty = f" x{t['quantity']}" if t.get("quantity") else ""
        prc = f" @ {t['price']}" if t.get("price") else ""
        src = f" [{t['source']}]" if t.get("source") else ""
        lines.append(f"`{ts}` {act} {sym}{qty}{prc}{src}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ═════════════════════════════════════════════════════════════════════════════
# WEBHOOK HTTP SERVER
# ═════════════════════════════════════════════════════════════════════════════

async def http_trade(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    action = body.get("action", "").upper()
    symbol = body.get("symbol", "").upper()
    if not action or not symbol:
        return web.json_response({"error": "action and symbol required"}, status=400)

    trade = {
        "action":      action,
        "symbol":      symbol,
        "quantity":    body.get("quantity") or body.get("qty") or body.get("contracts") or "",
        "price":       body.get("price") or body.get("fill_price") or "",
        "stop_loss":   body.get("stop_loss") or body.get("sl") or "",
        "take_profit": body.get("take_profit") or body.get("tp") or "",
        "source":      body.get("source") or body.get("platform") or "Webhook",
        "note":        body.get("note") or body.get("comment") or "",
    }
    asyncio.create_task(relay_trade(trade))
    return web.json_response({"status": "ok", "trade": f"{action} {symbol}"})


async def http_health(request: web.Request) -> web.Response:
    return web.json_response({"status": "online", "trades": len(trade_log)})


async def http_test(request: web.Request) -> web.Response:
    test = {
        "action": "BUY", "symbol": "ES", "quantity": "1",
        "price": "5250.25", "stop_loss": "5240.00", "take_profit": "5270.00",
        "source": "Test", "note": "Webhook test 🧪",
    }
    asyncio.create_task(relay_trade(test))
    return web.json_response({"status": "test trade sent to Telegram"})


async def start_http_server():
    app = web.Application()
    app.router.add_post("/trade",  http_trade)
    app.router.add_get("/health",  http_health)
    app.router.add_get("/test",    http_test)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", WEBHOOK_PORT).start()
    logger.info(f"HTTP server on port {WEBHOOK_PORT}")
    while True:
        await asyncio.sleep(3600)


# ═════════════════════════════════════════════════════════════════════════════
# MAIN
# ═════════════════════════════════════════════════════════════════════════════

async def main():
    global _app

    if not BOT_TOKEN:
        print("❌ BOT_TOKEN not set. Add it in Railway → Variables.")
        return

    _app = Application.builder().token(BOT_TOKEN).build()
    _app.add_handler(CommandHandler("start",   cmd_start))
    _app.add_handler(CommandHandler("help",    cmd_help))
    _app.add_handler(CommandHandler("status",  cmd_status))
    _app.add_handler(CommandHandler("trade",   cmd_trade))
    _app.add_handler(CommandHandler("history", cmd_history))

    http_task = asyncio.create_task(start_http_server())

    logger.info("🤖 Trade Relay Bot starting...")
    async with _app:
        await _app.start()
        await _app.updater.start_polling(drop_pending_updates=True)
        logger.info("✅ Bot live. Listening for trades...")
        await http_task


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Stopped.")
