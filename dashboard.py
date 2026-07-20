"""
CRT Reversal PRO — Web Dashboard

Flask-based web UI for controlling symbols, viewing status, and configuring settings.
"""

import logging
import os
import threading
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
import config

logger = logging.getLogger(__name__)

app = Flask(__name__, static_folder=None)


@app.errorhandler(500)
def server_error(e):
    return jsonify({"error": str(e)}), 500


@app.errorhandler(400)
def bad_request(e):
    return jsonify({"error": str(e)}), 400

# Shared state (set by telegram_bot.py)
bot_state = {
    "scanner_running": False,
    "scanning": False,
    "last_scan_time": None,
    "signals": [],
    "scan_errors": [],
    "positions": [],
    "balance": None,
}


def get_status():
    """Build full status snapshot."""
    connected = False
    try:
        from bybit_oauth import is_connected
        connected = is_connected()
    except Exception:
        pass
    return {
        "connected": connected,
        "auto_trade": config.AUTO_TRADE_ENABLED,
        "auto_trade_category": config.AUTO_TRADE_CATEGORY,
        "auto_trade_leverage": config.AUTO_TRADE_LEVERAGE,
        "auto_trade_qty": config.AUTO_TRADE_QTY_USDT,
        "scanner_running": bot_state["scanner_running"],
        "last_scan_time": bot_state["last_scan_time"],
        "signal_count": len(bot_state["signals"]),
        "symbols_count": len(config.SYMBOLS),
        "scan_interval": config.SCAN_INTERVAL,
        "timeframe": config.TIMEFRAME,
        "lookback_period": config.LOOKBACK_PERIOD,
        "environment": config.BYBIT_ENV,
        "supertrend_atr_period": config.SUPERTREND_ATR_PERIOD,
        "supertrend_factor": config.SUPERTREND_FACTOR,
        "ema_fast": config.EMA_FAST,
        "ema_slow": config.EMA_SLOW,
        "body_ratio_min": config.BODY_RATIO_MIN,
        "tp1_rr": config.TP1_RR,
        "tp2_rr": config.TP2_RR,
    }


# ── API Routes ──────────────────────────────────────────────

@app.route("/api/status")
def api_status():
    try:
        return jsonify(get_status())
    except Exception as e:
        logger.error(f"Status error: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/api/symbols", methods=["GET"])
def api_symbols_get():
    return jsonify({"symbols": config.SYMBOLS})


@app.route("/api/symbols", methods=["POST"])
def api_symbols_set():
    data = request.get_json()
    symbols = data.get("symbols")
    if not isinstance(symbols, list):
        return jsonify({"error": "symbols must be a list"}), 400
    config.SYMBOLS = [s.strip() for s in symbols if s.strip()]
    return jsonify({"symbols": config.SYMBOLS})


@app.route("/api/symbols/add", methods=["POST"])
def api_symbol_add():
    data = request.get_json()
    symbol = data.get("symbol", "").strip().upper()
    if not symbol:
        return jsonify({"error": "symbol required"}), 400
    if symbol not in config.SYMBOLS:
        config.SYMBOLS.append(symbol)
    return jsonify({"symbols": config.SYMBOLS})


@app.route("/api/symbols/remove", methods=["POST"])
def api_symbol_remove():
    data = request.get_json()
    symbol = data.get("symbol", "").strip()
    if symbol in config.SYMBOLS:
        config.SYMBOLS.remove(symbol)
    return jsonify({"symbols": config.SYMBOLS})


@app.route("/api/config", methods=["GET"])
def api_config_get():
    return jsonify({
        "timeframe": config.TIMEFRAME,
        "lookback_period": config.LOOKBACK_PERIOD,
        "scan_interval": config.SCAN_INTERVAL,
        "supertrend_atr_period": config.SUPERTREND_ATR_PERIOD,
        "supertrend_factor": config.SUPERTREND_FACTOR,
        "ema_fast": config.EMA_FAST,
        "ema_slow": config.EMA_SLOW,
        "body_ratio_min": config.BODY_RATIO_MIN,
        "tp1_rr": config.TP1_RR,
        "tp2_rr": config.TP2_RR,
        "auto_trade_enabled": config.AUTO_TRADE_ENABLED,
        "auto_trade_category": config.AUTO_TRADE_CATEGORY,
        "auto_trade_leverage": config.AUTO_TRADE_LEVERAGE,
        "auto_trade_qty_usdt": config.AUTO_TRADE_QTY_USDT,
        "bybit_env": config.BYBIT_ENV,
    })


@app.route("/api/config", methods=["POST"])
def api_config_set():
    data = request.get_json()
    if not data:
        return jsonify({"error": "No data provided"}), 400

    if "timeframe" in data:
        config.TIMEFRAME = data["timeframe"]
    if "lookback_period" in data:
        config.LOOKBACK_PERIOD = data["lookback_period"]
    if "scan_interval" in data:
        config.SCAN_INTERVAL = int(data["scan_interval"])
    if "supertrend_atr_period" in data:
        config.SUPERTREND_ATR_PERIOD = int(data["supertrend_atr_period"])
    if "supertrend_factor" in data:
        config.SUPERTREND_FACTOR = float(data["supertrend_factor"])
    if "ema_fast" in data:
        config.EMA_FAST = int(data["ema_fast"])
    if "ema_slow" in data:
        config.EMA_SLOW = int(data["ema_slow"])
    if "body_ratio_min" in data:
        config.BODY_RATIO_MIN = float(data["body_ratio_min"])
    if "tp1_rr" in data:
        config.TP1_RR = float(data["tp1_rr"])
    if "tp2_rr" in data:
        config.TP2_RR = float(data["tp2_rr"])
    if "auto_trade_enabled" in data:
        config.AUTO_TRADE_ENABLED = bool(data["auto_trade_enabled"])
    if "auto_trade_category" in data:
        config.AUTO_TRADE_CATEGORY = data["auto_trade_category"]
    if "auto_trade_leverage" in data:
        config.AUTO_TRADE_LEVERAGE = int(data["auto_trade_leverage"])
    if "auto_trade_qty_usdt" in data:
        config.AUTO_TRADE_QTY_USDT = float(data["auto_trade_qty_usdt"])
    if "bybit_env" in data:
        env = data["bybit_env"]
        if env in ("mainnet", "testnet"):
            config.BYBIT_ENV = env

    return jsonify({"success": True, **api_config_get().get_json()})


@app.route("/api/signals")
def api_signals():
    limit = request.args.get("limit", 50, type=int)
    signals = bot_state["signals"][-limit:]
    return jsonify({"signals": signals, "total": len(bot_state["signals"])})


@app.route("/api/scan", methods=["POST"])
def api_scan():
    """Trigger a manual scan in background."""
    if bot_state.get("scan_thread") and bot_state["scan_thread"].is_alive():
        return jsonify({"error": "Scan already in progress"}), 409

    def run_scan():
        bot_state["scanning"] = True
        try:
            from crt_reversal import detect_crt_signals
            import yfinance as yf
            import pandas as pd

            results = []
            for symbol in config.SYMBOLS:
                try:
                    ticker = yf.Ticker(symbol)
                    df = ticker.history(period=config.LOOKBACK_PERIOD, interval=config.TIMEFRAME)
                    if df.empty or len(df) < 5:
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
                        results.append(sig)
                except Exception as e:
                    bot_state["scan_errors"].append({"symbol": symbol, "error": str(e), "time": datetime.now().isoformat()})

            bot_state["signals"].extend(results)
            # Keep last 200 signals max
            if len(bot_state["signals"]) > 200:
                bot_state["signals"] = bot_state["signals"][-200:]
            bot_state["last_scan_time"] = datetime.now().isoformat()
        finally:
            bot_state["scanning"] = False

    t = threading.Thread(target=run_scan, daemon=True)
    bot_state["scan_thread"] = t
    t.start()
    return jsonify({"message": "Scan started"})


@app.route("/api/positions")
def api_positions():
    try:
        from bybit_oauth import is_connected
        if not is_connected():
            return jsonify({"error": "Not connected"}), 401
        from bybit_trading import get_positions
        result = get_positions(config.AUTO_TRADE_CATEGORY)
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/balance")
def api_balance():
    try:
        from bybit_oauth import is_connected
        if not is_connected():
            return jsonify({"error": "Not connected"}), 401
        from bybit_trading import verify_connection
        return jsonify(verify_connection())
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Frontend ─────────────────────────────────────────────────

STATIC_DIR = str(Path(__file__).parent / "static")


@app.route("/")
def serve_index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/favicon.ico")
def serve_favicon():
    return "", 204


@app.errorhandler(404)
def not_found(e):
    # Serve index.html for non-API routes (SPA fallback)
    if request.path.startswith("/api/"):
        return jsonify({"error": "Not found"}), 404
    if "." in request.path.split("/")[-1]:
        return jsonify({"error": "Not found"}), 404
    return send_from_directory(STATIC_DIR, "index.html")


def run_dashboard(host="0.0.0.0", port=8080):
    """Start the dashboard server."""
    logger.info(f"Dashboard starting on http://{host}:{port}")
    app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    run_dashboard()
