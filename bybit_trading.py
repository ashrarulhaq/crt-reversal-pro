"""
Bybit trading integration for CRT Reversal Bot.

Handles order execution via Bybit V5 API with HMAC-SHA256 signing.
Supports both direct API credentials and OAuth.
"""

import hashlib
import hmac
import json
import time
import urllib.request
import urllib.parse

import config


# Bybit API endpoints
BASE_URLS = {
    "mainnet": "https://api.bybit.com",
    "testnet": "https://api-testnet.bybit.com",
}


def get_base_url() -> str:
    return BASE_URLS.get(config.BYBIT_ENV, BASE_URLS["mainnet"])


def get_credentials() -> tuple[str, str] | None:
    """Get API credentials - tries direct config first, then OAuth."""
    # Direct credentials from config
    if config.BYBIT_API_KEY and config.BYBIT_API_SECRET:
        return (config.BYBIT_API_KEY, config.BYBIT_API_SECRET)

    # Try OAuth credentials
    try:
        import bybit_oauth
        return bybit_oauth.get_api_credentials()
    except:
        pass

    return None


def sign_request(api_key: str, api_secret: str, params: dict, recv_window: int = 5000) -> dict:
    """Sign a request for Bybit V5 API."""
    timestamp = str(int(time.time() * 1000))

    # Sort parameters
    sorted_params = dict(sorted(params.items()))
    param_str = "&".join(f"{k}={v}" for k, v in sorted_params.items())

    # Create signature payload
    sign_payload = f"{timestamp}{api_key}{recv_window}{param_str}"
    signature = hmac.new(
        api_secret.encode(),
        sign_payload.encode(),
        hashlib.sha256
    ).hexdigest()

    return {
        "X-BAPI-API-KEY": api_key,
        "X-BAPI-TIMESTAMP": timestamp,
        "X-BAPI-SIGN": signature,
        "X-BAPI-RECV-WINDOW": str(recv_window),
        "Content-Type": "application/json",
        "User-Agent": "crt-reversal-bot/1.0",
    }


def api_get(endpoint: str, params: dict = None) -> dict:
    """Make a GET request to Bybit API."""
    creds = get_credentials()
    if not creds:
        return {"error": "Not connected to Bybit. Please configure API credentials."}

    api_key, api_secret = creds
    base_url = get_base_url()

    query_string = urllib.parse.urlencode(params) if params else ""
    url = f"{base_url}{endpoint}"

    if query_string:
        url += f"?{query_string}"

    headers = sign_request(api_key, api_secret, params or {})
    req = urllib.request.Request(url, headers=headers, method="GET")

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        return {"error": f"API request failed: {e}"}


def api_post(endpoint: str, body: dict) -> dict:
    """Make a POST request to Bybit API."""
    creds = get_credentials()
    if not creds:
        return {"error": "Not connected to Bybit. Please configure API credentials."}

    api_key, api_secret = creds
    base_url = get_base_url()

    # Compact JSON body
    body_str = json.dumps(body, separators=(",", ":"))

    timestamp = str(int(time.time() * 1000))
    recv_window = "5000"

    # Create signature payload for POST
    sign_payload = f"{timestamp}{api_key}{recv_window}{body_str}"
    signature = hmac.new(
        api_secret.encode(),
        sign_payload.encode(),
        hashlib.sha256
    ).hexdigest()

    headers = {
        "X-BAPI-API-KEY": api_key,
        "X-BAPI-TIMESTAMP": timestamp,
        "X-BAPI-SIGN": signature,
        "X-BAPI-RECV-WINDOW": recv_window,
        "Content-Type": "application/json",
        "User-Agent": "crt-reversal-bot/1.0",
    }

    url = f"{base_url}{endpoint}"
    req = urllib.request.Request(url, data=body_str.encode(), headers=headers, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        return {"error": f"API request failed: {e}"}


def get_wallet_balance() -> dict:
    """Get wallet balance."""
    return api_get("/v5/account/wallet-balance", {"accountType": "UNIFIED"})


def get_positions(category: str = "linear", symbol: str = None) -> dict:
    """Get open positions."""
    params = {"category": category}
    if symbol:
        params["symbol"] = symbol
    return api_get("/v5/position/list", params)


def get_ticker(symbol: str, category: str = "linear") -> dict:
    """Get ticker information."""
    return api_get("/v5/market/tickers", {"category": category, "symbol": symbol})


def set_leverage(symbol: str, leverage: int, category: str = "linear") -> dict:
    """Set leverage for a symbol."""
    return api_post("/v5/position/set-leverage", {
        "category": category,
        "symbol": symbol,
        "buyLeverage": str(leverage),
        "sellLeverage": str(leverage),
    })


def place_market_order(
    symbol: str,
    side: str,
    qty: str,
    category: str = "linear",
    take_profit: str = None,
    stop_loss: str = None,
) -> dict:
    """Place a market order."""
    body = {
        "category": category,
        "symbol": symbol,
        "side": side,
        "orderType": "Market",
        "qty": qty,
    }

    if take_profit:
        body["takeProfit"] = take_profit
    if stop_loss:
        body["stopLoss"] = stop_loss

    return api_post("/v5/order/create", body)


def cancel_order(symbol: str, order_id: str, category: str = "linear") -> dict:
    """Cancel an order."""
    return api_post("/v5/order/cancel", {
        "category": category,
        "symbol": symbol,
        "orderId": order_id,
    })


def close_position(symbol: str, side: str, qty: str, category: str = "linear") -> dict:
    """Close a position."""
    close_side = "Sell" if side == "Buy" else "Buy"
    return place_market_order(symbol=symbol, side=close_side, qty=qty, category=category)


def execute_crt_trade(signal: dict) -> dict:
    """Execute a trade based on CRT signal."""
    if not config.AUTO_TRADE_ENABLED:
        return {"skipped": True, "reason": "Auto-trade disabled"}

    symbol = signal["symbol"].replace("-", "").replace("=X", "")

    # Map Yahoo Finance symbols to Bybit symbols
    symbol_map = {
        "BTCUSD": "BTCUSDT",
        "ETHUSD": "ETHUSDT",
        "SOLUSD": "SOLUSDT",
        "BNBUSD": "BNBUSDT",
        "XRPUSD": "XRPUSDT",
        "DOGEUSD": "DOGEUSDT",
        "ADAUSD": "ADAUSDT",
        "AVAXUSD": "AVAXUSDT",
    }

    bybit_symbol = symbol_map.get(symbol, symbol + "USDT")

    # Get current price for qty calculation
    ticker = get_ticker(bybit_symbol, config.AUTO_TRADE_CATEGORY)
    if "error" in ticker:
        return ticker

    try:
        current_price = float(ticker["result"]["list"][0]["lastPrice"])
    except (KeyError, IndexError):
        return {"error": "Failed to get current price"}

    # Calculate qty in base currency
    qty = config.AUTO_TRADE_QTY_USDT / current_price
    qty_str = f"{qty:.6f}"

    # Set leverage
    leverage_result = set_leverage(bybit_symbol, config.AUTO_TRADE_LEVERAGE, config.AUTO_TRADE_CATEGORY)
    if "error" in leverage_result and leverage_result.get("retCode") != 0:
        print(f"[WARN] Leverage setting: {leverage_result}")

    # Place order
    side = "Buy" if signal["direction"] == "BUY" else "Sell"

    result = place_market_order(
        symbol=bybit_symbol,
        side=side,
        qty=qty_str,
        category=config.AUTO_TRADE_CATEGORY,
        take_profit=str(signal["tp1"]),
        stop_loss=str(signal["sl"]),
    )

    if result.get("retCode") == 0:
        return {
            "success": True,
            "symbol": bybit_symbol,
            "side": side,
            "qty": qty_str,
            "entry": signal["entry"],
            "sl": signal["sl"],
            "tp1": signal["tp1"],
            "tp2": signal["tp2"],
            "orderId": result["result"].get("orderId"),
        }
    else:
        return {"error": result.get("retMsg", "Unknown error"), "retCode": result.get("retCode")}


def verify_connection() -> dict:
    """Verify Bybit connection and return account info."""
    creds = get_credentials()
    if not creds:
        return {"error": "No API credentials configured. Add BYBIT_API_KEY and BYBIT_API_SECRET to .env"}

    balance = get_wallet_balance()

    if "error" in balance:
        return balance

    if balance.get("retCode") != 0:
        return {"error": balance.get("retMsg", "Unknown error"), "retCode": balance.get("retCode")}

    try:
        accounts = balance["result"]["list"]
        if not accounts:
            return {"error": "No accounts found"}

        account = accounts[0]
        usdt_balance = None

        for coin in account.get("coin", []):
            if coin["coin"] == "USDT":
                usdt_balance = float(coin["equity"])
                break

        return {
            "success": True,
            "account_type": account.get("accountType"),
            "usdt_balance": usdt_balance,
            "total_equity": float(account.get("totalEquity", 0)),
        }

    except Exception as e:
        return {"error": f"Failed to parse balance: {e}"}
