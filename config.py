import os
from dotenv import load_dotenv

load_dotenv()

# Telegram
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# Symbols to scan (Bybit format - crypto only)
SYMBOLS = [
    "BTC-USD", "ETH-USD", "SOL-USD", "BNB-USD", "XRP-USD",
    "DOGE-USD", "ADA-USD", "AVAX-USD", "DOT-USD", "LINK-USD",
    "MATIC-USD", "UNI-USD", "ATOM-USD",
]

# Scan interval in seconds
SCAN_INTERVAL = int(os.getenv("SCAN_INTERVAL", "300"))  # 5 minutes default

# CRT Strategy Parameters
TIMEFRAME = os.getenv("TIMEFRAME", "1h")        # Bybit interval: 1m,5m,15m,30m,1h,4h,1d
LOOKBACK_PERIOD = os.getenv("LOOKBACK_PERIOD", "5d")  # yfinance period: 1d,5d,1mo,3mo
SUPERTREND_ATR_PERIOD = 10
SUPERTREND_FACTOR = 2.0
EMA_FAST = 9
EMA_SLOW = 21
BODY_RATIO_MIN = 60.0   # minimum mother candle body ratio %
TP1_RR = 2.0            # TP1 risk-reward multiplier
TP2_RR = 4.0            # TP2 risk-reward multiplier

# Bybit Environment
BYBIT_ENV = os.getenv("BYBIT_ENV", "mainnet")  # mainnet or testnet

# Bybit API Credentials (direct - no OAuth needed)
BYBIT_API_KEY = os.getenv("BYBIT_API_KEY", "")
BYBIT_API_SECRET = os.getenv("BYBIT_API_SECRET", "")

# OAuth settings (optional)
BYBIT_CRED_DIR = os.getenv("BYBIT_CRED_DIR", "")

# Auto-trade settings
AUTO_TRADE_ENABLED = os.getenv("AUTO_TRADE_ENABLED", "false").lower() == "true"
AUTO_TRADE_CATEGORY = os.getenv("AUTO_TRADE_CATEGORY", "linear")  # spot or linear
AUTO_TRADE_LEVERAGE = int(os.getenv("AUTO_TRADE_LEVERAGE", "5"))
AUTO_TRADE_QTY_USDT = float(os.getenv("AUTO_TRADE_QTY_USDT", "50"))  # order size in USDT
