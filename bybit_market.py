"""
Bybit Market Data - Fetch kline/candlestick data from Bybit API.
"""

import time
import urllib.request
import urllib.parse
import json
from datetime import datetime, timezone, timedelta

import pandas as pd

import config


# Bybit API endpoints
BASE_URLS = {
    "mainnet": "https://api.bybit.com",
    "testnet": "https://api-testnet.bybit.com",
}

# Interval mapping for Bybit API
INTERVAL_MAP = {
    "1m": "1",
    "3m": "3",
    "5m": "5",
    "15m": "15",
    "30m": "30",
    "1h": "60",
    "2h": "120",
    "4h": "240",
    "6h": "360",
    "12h": "720",
    "1d": "D",
    "1w": "W",
    "1M": "M",
}


def get_base_url() -> str:
    return BASE_URLS.get(config.BYBIT_ENV, BASE_URLS["mainnet"])


def fetch_kline(symbol: str, interval: str = "60", limit: int = 200) -> pd.DataFrame | None:
    """
    Fetch kline/candlestick data from Bybit.
    
    Args:
        symbol: Trading pair (e.g., "BTCUSDT")
        interval: Kline interval (1, 3, 5, 15, 30, 60, 120, 240, 360, 720, D, W, M)
        limit: Number of candles (max 1000)
    
    Returns:
        DataFrame with OHLCV data or None on failure
    """
    base_url = get_base_url()
    params = {
        "category": "linear",
        "symbol": symbol,
        "interval": interval,
        "limit": str(min(limit, 1000)),
    }

    url = f"{base_url}/v5/market/kline?{urllib.parse.urlencode(params)}"

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "crt-reversal-bot/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())

        if data.get("retCode") != 0:
            print(f"[ERROR] Bybit kline API error: {data.get('retMsg')}")
            return None

        klines = data["result"]["list"]
        if not klines:
            return None

        # Bybit returns: [startTime, openPrice, highPrice, lowPrice, closePrice, volume, turnover]
        # Reverse to chronological order (oldest first)
        klines.reverse()

        df = pd.DataFrame(klines, columns=["startTime", "Open", "High", "Low", "Close", "Volume", "Turnover"])

        # Convert types
        df["Open"] = pd.to_numeric(df["Open"])
        df["High"] = pd.to_numeric(df["High"])
        df["Low"] = pd.to_numeric(df["Low"])
        df["Close"] = pd.to_numeric(df["Close"])
        df["Volume"] = pd.to_numeric(df["Volume"])

        # Convert timestamp to datetime
        df["startTime"] = pd.to_datetime(pd.to_numeric(df["startTime"]), unit="ms")
        df.set_index("startTime", inplace=True)

        return df[["Open", "High", "Low", "Close", "Volume"]]

    except Exception as e:
        print(f"[ERROR] Failed to fetch kline for {symbol}: {e}")
        return None


def get_symbol_info(symbol: str) -> dict | None:
    """Get symbol information from Bybit."""
    base_url = get_base_url()
    url = f"{base_url}/v5/market/instruments-info?category=linear&symbol={symbol}"

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "crt-reversal-bot/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())

        if data.get("retCode") != 0 or not data["result"]["list"]:
            return None

        return data["result"]["list"][0]

    except Exception as e:
        print(f"[ERROR] Failed to get symbol info for {symbol}: {e}")
        return None


def get_ticker_price(symbol: str) -> float | None:
    """Get current ticker price from Bybit."""
    base_url = get_base_url()
    url = f"{base_url}/v5/market/tickers?category=linear&symbol={symbol}"

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "crt-reversal-bot/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())

        if data.get("retCode") != 0 or not data["result"]["list"]:
            return None

        return float(data["result"]["list"][0]["lastPrice"])

    except Exception as e:
        print(f"[ERROR] Failed to get ticker for {symbol}: {e}")
        return None


def map_yahoo_to_bybit(yahoo_symbol: str) -> str:
    """Convert Yahoo Finance symbol to Bybit symbol."""
    symbol_map = {
        "BTC-USD": "BTCUSDT",
        "ETH-USD": "ETHUSDT",
        "SOL-USD": "SOLUSDT",
        "BNB-USD": "BNBUSDT",
        "XRP-USD": "XRPUSDT",
        "DOGE-USD": "DOGEUSDT",
        "ADA-USD": "ADAUSDT",
        "AVAX-USD": "AVAXUSDT",
        "DOT-USD": "DOTUSDT",
        "MATIC-USD": "MATICUSDT",
        "LINK-USD": "LINKUSDT",
        "UNI-USD": "UNIUSDT",
    }

    # Direct mapping
    if yahoo_symbol in symbol_map:
        return symbol_map[yahoo_symbol]

    # Try to construct symbol
    if "-USD" in yahoo_symbol:
        base = yahoo_symbol.replace("-USD", "")
        return f"{base}USDT"

    if "=X" in yahoo_symbol:
        # Forex pair - not supported on Bybit linear
        return None

    # Stocks - not supported on Bybit
    return None


def map_interval(timeframe: str) -> str:
    """Map timeframe string to Bybit interval."""
    return INTERVAL_MAP.get(timeframe, "60")
