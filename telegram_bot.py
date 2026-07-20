"""
CRT Reversal PRO — Telegram Bot with Bybit OAuth Integration

Periodically scans symbols for CRT Reversal setups and sends alerts to Telegram.
Supports Bybit OAuth authorization and optional auto-trading.
"""

import asyncio
import logging
import threading
from datetime import datetime, timezone, timedelta

from telegram import Bot, Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes

import config
from crt_reversal import detect_crt_signals
import bybit_oauth
import bybit_trading
import bybit_market
import dashboard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

# OAuth state management
oauth_states = {}


def fetch_ohlcv(symbol: str) -> "pd.DataFrame | None":
    """Fetch OHLCV data from Bybit."""
    try:
        # Convert Yahoo symbol to Bybit symbol
        bybit_symbol = bybit_market.map_yahoo_to_bybit(symbol)
        if not bybit_symbol:
            logger.warning(f"Symbol {symbol} not supported on Bybit")
            return None

        # Get Bybit interval
        interval = bybit_market.map_interval(config.TIMEFRAME)

        # Fetch kline data
        df = bybit_market.fetch_kline(bybit_symbol, interval=interval, limit=200)
        if df is None or len(df) < 5:
            return None

        return df
    except Exception as e:
        logger.warning(f"Failed to fetch {symbol}: {e}")
        return None


def format_signal_message(signal: dict) -> str:
    direction_emoji = "🟢" if signal["direction"] == "BUY" else "🔴"
    direction_word = "LONG" if signal["direction"] == "BUY" else "SHORT"

    # Convert timestamp to GMT+5:30
    try:
        ts = signal['timestamp']
        if ' ' in ts:
            dt = datetime.strptime(ts, '%Y-%m-%d %H:%M:%S%z')
        else:
            dt = datetime.strptime(ts, '%Y-%m-%d %H:%M:%S')
            dt = dt.replace(tzinfo=timezone.utc)
        ist = timezone(timedelta(hours=5, minutes=30))
        dt_ist = dt.astimezone(ist)
        time_str = dt_ist.strftime('%Y-%m-%d %H:%M:%S IST')
    except:
        time_str = signal['timestamp']

    return (
        f"{direction_emoji} *CRT Reversal {signal['direction']}*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"*Symbol:* `{signal['symbol']}`\n"
        f"*Direction:* {direction_word}\n"
        f"*Time:* {time_str}\n\n"
        f"📌 *Entry:* `{signal['entry']}`\n"
        f"🛑 *SL:* `{signal['sl']}`\n"
        f"🎯 *TP1:* `{signal['tp1']}`\n"
        f"🎯 *TP2:* `{signal['tp2']}`\n\n"
        f"📐 *Mother Range:*\n"
        f"  High: `{signal['mother_high']}`\n"
        f"  Low: `{signal['mother_low']}`\n"
    )


async def send_telegram(bot: Bot, chat_id: str, text: str, reply_markup=None):
    try:
        await bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=reply_markup,
        )
    except Exception as e:
        logger.error(f"Telegram send failed: {e}")


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /start command."""
    welcome = (
        "🤖 *CRT Reversal PRO Bot*\n\n"
        "Available commands:\n"
        "/scan - Scan for CRT signals now\n"
        "/connect - Connect to Bybit via OAuth\n"
        "/disconnect - Disconnect from Bybit\n"
        "/status - Check bot and Bybit status\n"
        "/autotrade - Toggle auto-trading\n"
        "/balance - Check Bybit balance\n"
    )
    await update.message.reply_text(welcome, parse_mode=ParseMode.MARKDOWN)


async def scan_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /scan command."""
    await update.message.reply_text("🔍 Scanning for CRT signals...")

    chat_id = str(update.effective_chat.id)
    seen_signals = set()
    signals_found = 0

    for symbol in config.SYMBOLS:
        df = fetch_ohlcv(symbol)
        if df is None:
            continue

        signals = detect_crt_signals(
            df,
            body_ratio_min=config.BODY_RATIO_MIN,
            atr_period=config.SUPERTREND_ATR_PERIOD,
            atr_factor=config.SUPERTREND_FACTOR,
            ema_fast_len=config.EMA_FAST,
            ema_slow_len=config.EMA_SLOW,
            tp1_rr=config.TP1_RR,
            tp2_rr=config.TP2_RR,
        )

        for sig in signals:
            sig["symbol"] = symbol
            key = f"{symbol}|{sig['direction']}|{sig['timestamp']}"
            if key in seen_signals:
                continue
            seen_signals.add(key)

            signals_found += 1
            msg = format_signal_message(sig)

            # Add trade button if connected
            if bybit_oauth.is_connected() and config.AUTO_TRADE_ENABLED:
                keyboard = InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton("🟢 Execute Trade", callback_data=f"trade_{symbol}_{sig['direction']}"),
                        InlineKeyboardButton("❌ Skip", callback_data="skip"),
                    ]
                ])
                await send_telegram(context.bot, chat_id, msg, reply_markup=keyboard)
            else:
                await send_telegram(context.bot, chat_id, msg)

        await asyncio.sleep(0.5)

    if signals_found == 0:
        await update.message.reply_text("✅ No CRT signals found in this scan.")


async def connect_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /connect command - start OAuth flow."""
    chat_id = str(update.effective_chat.id)

    # Check if already connected
    if bybit_oauth.is_connected():
        await update.message.reply_text("✅ Already connected to Bybit. Use /disconnect first.")
        return

    await update.message.reply_text("🔐 Starting Bybit OAuth authorization...")

    # Start OAuth flow
    result = bybit_oauth.start_oauth_flow()

    if "error" in result:
        await update.message.reply_text(f"❌ Error: {result['error']}")
        return

    # Store state for this chat
    oauth_states[chat_id] = {
        "init_file": result.get("init_file"),
        "output_file": result.get("output_file"),
        "authorize_url": result.get("authorize_url"),
    }

    # Send authorization link
    auth_msg = (
        f"[{config.BYBIT_ENV.upper()}] Please click the link below to authorize your Bybit account:\n\n"
        f"{result['authorize_url']}\n\n"
        f"After authorization, you'll receive a code. Please paste it here."
    )

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔗 Open Authorization Page", url=result["authorize_url"])]
    ])

    await update.message.reply_text(auth_msg, reply_markup=keyboard)


async def handle_authorization_code(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle authorization code from user."""
    chat_id = str(update.effective_chat.id)
    code = update.message.text.strip()

    if chat_id not in oauth_states:
        return

    state = oauth_states[chat_id]

    await update.message.reply_text("🔄 Processing authorization code...")

    # Exchange code for tokens
    result = bybit_oauth.exchange_code(
        code=code,
        init_file=state["init_file"],
        output_file=state["output_file"],
    )

    if "error" in result:
        await update.message.reply_text(f"❌ Error: {result['error']}")
        del oauth_states[chat_id]
        return

    if result.get("needs_sub_account_selection"):
        # Show sub-account selection
        accounts = result.get("accounts", [])
        can_create = result.get("can_create", False)

        keyboard_buttons = []
        for i, account in enumerate(accounts):
            callback_data = f"select_account_{account['sub_member_id']}"
            keyboard_buttons.append([
                InlineKeyboardButton(
                    f"{account.get('nickname', 'Account')} ({account['sub_member_id']})",
                    callback_data=callback_data,
                )
            ])

        if can_create:
            keyboard_buttons.append([
                InlineKeyboardButton("➕ Create New AI Sub-account", callback_data="create_account")
            ])

        keyboard = InlineKeyboardMarkup(keyboard_buttons)

        await update.message.reply_text(
            "📋 *Select AI Sub-account:*\n\n"
            "Choose which sub-account to use for trading:",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=keyboard,
        )
    else:
        # Direct success
        await update.message.reply_text(
            "✅ *Bybit Authorization Successful!*\n\n"
            f"API Key: `{result.get('api_key_masked', 'N/A')}`\n"
            "You can now use /balance and /autotrade commands.",
            parse_mode=ParseMode.MARKDOWN,
        )
        del oauth_states[chat_id]


async def select_account_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle sub-account selection callback."""
    query = update.callback_query
    await query.answer()

    chat_id = str(query.message.chat_id)
    data = query.data

    if chat_id not in oauth_states:
        await query.edit_message_text("❌ Session expired. Please use /connect again.")
        return

    state = oauth_states[chat_id]

    if data == "create_account":
        # Create new sub-account
        result = bybit_oauth.create_sub_account(state["output_file"])
    else:
        # Select existing account
        sub_member_id = data.replace("select_account_", "")
        result = bybit_oauth.select_sub_account(sub_member_id, state["output_file"])

    if "error" in result:
        await query.edit_message_text(f"❌ Error: {result['error']}")
        del oauth_states[chat_id]
        return

    await query.edit_message_text(
        "✅ *Bybit Authorization Successful!*\n\n"
        f"API Key: `{result.get('api_key_masked', 'N/A')}`\n"
        "You can now use /balance and /autotrade commands.",
        parse_mode=ParseMode.MARKDOWN,
    )
    del oauth_states[chat_id]


async def disconnect_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /disconnect command."""
    cred_path = bybit_oauth.get_credential_path()

    try:
        import os
        if os.path.exists(cred_path):
            os.remove(cred_path)
        await update.message.reply_text("✅ Disconnected from Bybit.")
    except Exception as e:
        await update.message.reply_text(f"❌ Error disconnecting: {e}")


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /status command."""
    # Check for direct API credentials first
    has_direct_creds = bool(config.BYBIT_API_KEY and config.BYBIT_API_SECRET)
    oauth_connected = bybit_oauth.is_connected()
    connected = has_direct_creds or oauth_connected
    auto_trade = config.AUTO_TRADE_ENABLED

    cred_source = "Direct API" if has_direct_creds else ("OAuth" if oauth_connected else "None")

    status_msg = (
        "📊 *Bot Status*\n\n"
        f"🔌 Bybit Connection: {'✅ Connected' if connected else '❌ Disconnected'}\n"
        f"🔑 Credential Source: {cred_source}\n"
        f"⚡ Auto-Trade: {'✅ Enabled' if auto_trade else '❌ Disabled'}\n"
        f"⏰ Scan Interval: {config.SCAN_INTERVAL}s\n"
        f"📈 Timeframe: {config.TIMEFRAME}\n"
        f"🎯 Symbols: {len(config.SYMBOLS)}\n"
        f"🌐 Environment: {config.BYBIT_ENV.upper()}\n"
    )

    await update.message.reply_text(status_msg, parse_mode=ParseMode.MARKDOWN)


async def debug_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /debug command - show credential status."""
    import os

    cred_path = bybit_oauth.get_credential_path()
    file_exists = os.path.exists(cred_path)

    debug_msg = "🔧 *Debug Info*\n\n"
    debug_msg += f"📁 Credential Path: `{cred_path}`\n"
    debug_msg += f"📄 File Exists: {'✅' if file_exists else '❌'}\n\n"

    if file_exists:
        try:
            with open(cred_path, "r") as f:
                cred = json.load(f)
            debug_msg += f"🔑 Keys: `{', '.join(cred.keys())}`\n"
            debug_msg += f"🤖 Has AI Account: {'✅' if 'ai-account' in cred else '❌'}\n"
            debug_msg += f"🎫 Has Access Token: {'✅' if 'access_token' in cred else '❌'}\n"
            debug_msg += f"🔄 Has Refresh Token: {'✅' if 'refresh_token' in cred else '❌'}\n"
            debug_msg += f"🌍 Env: `{cred.get('env', 'N/A')}`\n"

            if 'ai-account' in cred:
                ai = cred['ai-account']
                debug_msg += f"\n📋 AI Account:\n"
                debug_msg += f"  - API Key: `{ai.get('api_key', 'N/A')[:10]}...`\n"
                debug_msg += f"  - Sub ID: `{ai.get('sub_member_id', 'N/A')}`\n"
        except Exception as e:
            debug_msg += f"❌ Error reading file: {e}\n"
    else:
        debug_msg += "\n💡 Run `/connect` to authorize Bybit\n"

    await update.message.reply_text(debug_msg, parse_mode=ParseMode.MARKDOWN)


async def autotrade_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /autotrade command."""
    has_direct_creds = bool(config.BYBIT_API_KEY and config.BYBIT_API_SECRET)
    if not has_direct_creds and not bybit_oauth.is_connected():
        await update.message.reply_text("❌ Please configure API credentials in .env or use /connect")
        return

    # Show account selection
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎮 Demo Account (Testnet)", callback_data="autotrade_demo"),
            InlineKeyboardButton("💰 Real Account (Mainnet)", callback_data="autotrade_real"),
        ],
        [InlineKeyboardButton("❌ Disable Auto-Trade", callback_data="autotrade_disable")],
    ])

    current_env = "🎮 DEMO" if config.BYBIT_ENV == "testnet" else "💰 REAL"
    current_status = "✅ Enabled" if config.AUTO_TRADE_ENABLED else "❌ Disabled"

    await update.message.reply_text(
        f"⚡ *Auto-Trade Settings*\n\n"
        f"Current Status: {current_status}\n"
        f"Current Account: {current_env}\n\n"
        f"Select account type for auto-trading:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=keyboard,
    )


async def autotrade_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle auto-trade account selection callback."""
    query = update.callback_query
    await query.answer()

    data = query.data

    if data == "autotrade_demo":
        config.BYBIT_ENV = "testnet"
        config.AUTO_TRADE_ENABLED = True
        await query.edit_message_text(
            "✅ *Auto-Trade Enabled (DEMO/Testnet)*\n\n"
            f"Order Size: {config.AUTO_TRADE_QTY_USDT} USDT\n"
            f"Leverage: {config.AUTO_TRADE_LEVERAGE}x\n"
            f"Category: {config.AUTO_TRADE_CATEGORY}\n\n"
            "🎮 Using testnet - no real funds at risk",
            parse_mode=ParseMode.MARKDOWN,
        )
    elif data == "autotrade_real":
        config.BYBIT_ENV = "mainnet"
        config.AUTO_TRADE_ENABLED = True
        await query.edit_message_text(
            "✅ *Auto-Trade Enabled (REAL/Mainnet)*\n\n"
            f"Order Size: {config.AUTO_TRADE_QTY_USDT} USDT\n"
            f"Leverage: {config.AUTO_TRADE_LEVERAGE}x\n"
            f"Category: {config.AUTO_TRADE_CATEGORY}\n\n"
            "💰 Using mainnet - REAL funds will be used!",
            parse_mode=ParseMode.MARKDOWN,
        )
    elif data == "autotrade_disable":
        config.AUTO_TRADE_ENABLED = False
        await query.edit_message_text("❌ Auto-Trade Disabled")


async def balance_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /balance command."""
    has_direct_creds = bool(config.BYBIT_API_KEY and config.BYBIT_API_SECRET)
    if not has_direct_creds and not bybit_oauth.is_connected():
        await update.message.reply_text("❌ Please configure API credentials in .env or use /connect")
        return

    await update.message.reply_text("💰 Fetching balance...")

    result = bybit_trading.verify_connection()

    if "error" in result:
        await update.message.reply_text(f"❌ Error: {result['error']}")
        return

    balance_msg = (
        "💰 *Bybit Account Balance*\n\n"
        f"Account Type: {result.get('account_type', 'N/A')}\n"
        f"USDT Balance: `{result.get('usdt_balance', 0):.2f}`\n"
        f"Total Equity: `{result.get('total_equity', 0):.2f}` USDT\n"
    )

    await update.message.reply_text(balance_msg, parse_mode=ParseMode.MARKDOWN)


async def trade_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle trade execution callback."""
    query = update.callback_query
    await query.answer()

    data = query.data

    if data == "skip":
        await query.edit_message_text("⏭️ Trade skipped.")
        return

    if data.startswith("trade_"):
        parts = data.split("_")
        if len(parts) >= 3:
            symbol = parts[1]
            direction = parts[2]

            # Create a mock signal for execution
            signal = {
                "symbol": symbol,
                "direction": direction,
                "entry": 0,  # Will be filled by trading module
                "sl": 0,
                "tp1": 0,
                "tp2": 0,
            }

            await query.edit_message_text("🔄 Executing trade...")

            result = bybit_trading.execute_crt_trade(signal)

            if result.get("success"):
                await query.edit_message_text(
                    f"✅ *Trade Executed!*\n\n"
                    f"Symbol: {result['symbol']}\n"
                    f"Side: {result['side']}\n"
                    f"Qty: {result['qty']}\n"
                    f"Order ID: {result.get('orderId', 'N/A')}",
                    parse_mode=ParseMode.MARKDOWN,
                )
            else:
                await query.edit_message_text(f"❌ Trade failed: {result.get('error', 'Unknown error')}")


async def scan_all(bot: Bot, chat_id: str, seen_signals: set):
    """Scan all symbols and send new signals."""
    logger.info(f"Scanning {len(config.SYMBOLS)} symbols...")
    dashboard.bot_state["scanning"] = True

    for symbol in config.SYMBOLS:
        df = fetch_ohlcv(symbol)
        if df is None:
            continue

        signals = detect_crt_signals(
            df,
            body_ratio_min=config.BODY_RATIO_MIN,
            atr_period=config.SUPERTREND_ATR_PERIOD,
            atr_factor=config.SUPERTREND_FACTOR,
            ema_fast_len=config.EMA_FAST,
            ema_slow_len=config.EMA_SLOW,
            tp1_rr=config.TP1_RR,
            tp2_rr=config.TP2_RR,
        )

        for sig in signals:
            sig["symbol"] = symbol
            key = f"{symbol}|{sig['direction']}|{sig['timestamp']}"
            if key in seen_signals:
                continue
            seen_signals.add(key)

            # Push to dashboard
            dashboard.bot_state["signals"].append(sig)
            if len(dashboard.bot_state["signals"]) > 200:
                dashboard.bot_state["signals"] = dashboard.bot_state["signals"][-200:]

            msg = format_signal_message(sig)

            # Add trade button if connected and auto-trade enabled
            if bybit_oauth.is_connected() and config.AUTO_TRADE_ENABLED:
                keyboard = InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton("🟢 Execute Trade", callback_data=f"trade_{symbol}_{sig['direction']}"),
                        InlineKeyboardButton("❌ Skip", callback_data="skip"),
                    ]
                ])
                await send_telegram(bot, chat_id, msg, reply_markup=keyboard)
            else:
                await send_telegram(bot, chat_id, msg)

        # Small delay to avoid rate limits
        await asyncio.sleep(0.5)

    dashboard.bot_state["last_scan_time"] = datetime.now().isoformat()
    dashboard.bot_state["scanning"] = False
    logger.info("Scan complete.")


async def post_init(application: Application):
    """Post initialization hook."""
    bot = application.bot
    chat_id = config.TELEGRAM_CHAT_ID

    # Start dashboard server in background thread
    dashboard.bot_state["scanner_running"] = True
    dash_thread = threading.Thread(
        target=dashboard.run_dashboard,
        kwargs={"host": "0.0.0.0", "port": 8080},
        daemon=True,
    )
    dash_thread.start()
    logger.info("Dashboard running at http://localhost:8080")

    if not chat_id:
        logger.warning("TELEGRAM_CHAT_ID not set. Bot will only respond to commands.")
        return

    # Send startup message
    connected = bybit_oauth.is_connected()
    startup_msg = (
        "🤖 *CRT Reversal Bot Started*\n\n"
        f"📊 Scanning {len(config.SYMBOLS)} symbols every {config.SCAN_INTERVAL}s\n"
        f"⏰ Timeframe: {config.TIMEFRAME}\n"
        f"📐 Min Body Ratio: {config.BODY_RATIO_MIN}%\n"
        f"🔌 Bybit: {'✅ Connected' if connected else '❌ Disconnected'}\n"
        f"⚡ Auto-Trade: {'✅ Enabled' if config.AUTO_TRADE_ENABLED else '❌ Disabled'}\n"
        f"🌐 Dashboard: http://localhost:8080\n"
    )

    await send_telegram(bot, chat_id, startup_msg)

    # Start background scanning
    asyncio.create_task(background_scanner(bot, chat_id))


async def background_scanner(bot: Bot, chat_id: str):
    """Background task for periodic scanning."""
    seen_signals: set[str] = set()

    while True:
        try:
            await scan_all(bot, chat_id, seen_signals)
        except Exception as e:
            logger.error(f"Scan error: {e}")
        await asyncio.sleep(config.SCAN_INTERVAL)


def main():
    """Main entry point."""
    if not config.TELEGRAM_BOT_TOKEN:
        logger.error("Set TELEGRAM_BOT_TOKEN in .env")
        return

    # Create application
    application = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()

    # Add command handlers
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("scan", scan_command))
    application.add_handler(CommandHandler("connect", connect_command))
    application.add_handler(CommandHandler("disconnect", disconnect_command))
    application.add_handler(CommandHandler("status", status_command))
    application.add_handler(CommandHandler("autotrade", autotrade_command))
    application.add_handler(CommandHandler("balance", balance_command))
    application.add_handler(CommandHandler("debug", debug_command))

    # Add callback handlers
    application.add_handler(CallbackQueryHandler(select_account_callback, pattern="^(select_account_|create_account)"))
    application.add_handler(CallbackQueryHandler(trade_callback, pattern="^(trade_|skip)"))
    application.add_handler(CallbackQueryHandler(autotrade_callback, pattern="^autotrade_"))

    # Add message handler for authorization codes
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_authorization_code))

    # Set post init hook
    application.post_init = post_init

    # Run bot
    logger.info("Starting CRT Reversal Bot...")
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
