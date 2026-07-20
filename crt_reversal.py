"""
CRT Reversal PRO — Python port of the Pine Script indicator.

Detects Mother-Daughter candle reversal setups filtered by SuperTrend.
"""

import numpy as np
import pandas as pd


def compute_ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()


def compute_atr(df: pd.DataFrame, period: int) -> pd.Series:
    high = df["High"]
    low = df["Low"]
    close = df["Close"]
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean()


def compute_supertrend(df: pd.DataFrame, atr_period: int, factor: float):
    """Returns (supertrend_value, direction) where direction < 0 = bullish, > 0 = bearish."""
    atr = compute_atr(df, atr_period)
    hl2 = (df["High"] + df["Low"]) / 2

    upper_band = hl2 + factor * atr
    lower_band = hl2 - factor * atr

    st = pd.Series(np.nan, index=df.index)
    direction = pd.Series(1, index=df.index)

    for i in range(len(df)):
        if i == 0:
            st.iloc[i] = upper_band.iloc[i]
            continue

        prev_st = st.iloc[i - 1]
        prev_dir = direction.iloc[i - 1]

        if prev_dir < 0:  # was bullish
            st.iloc[i] = min(upper_band.iloc[i], prev_st) if df["Close"].iloc[i] <= prev_st else upper_band.iloc[i]
        else:  # was bearish
            st.iloc[i] = max(lower_band.iloc[i], prev_st) if df["Close"].iloc[i] >= prev_st else lower_band.iloc[i]

        if df["Close"].iloc[i] > prev_st and prev_dir > 0:
            direction.iloc[i] = -1
        elif df["Close"].iloc[i] < prev_st and prev_dir < 0:
            direction.iloc[i] = 1
        else:
            direction.iloc[i] = prev_dir

    return st, direction


def detect_crt_signals(
    df: pd.DataFrame,
    body_ratio_min: float = 60.0,
    atr_period: int = 10,
    atr_factor: float = 2.0,
    ema_fast_len: int = 9,
    ema_slow_len: int = 21,
    tp1_rr: float = 2.0,
    tp2_rr: float = 4.0,
) -> list[dict]:
    """
    Scan a DataFrame (OHLCV) for CRT Reversal signals.

    Returns a list of signal dicts with keys:
      symbol, direction, entry, sl, tp1, tp2, mother_high, mother_low, bar_index
    """
    if len(df) < 5:
        return []

    ema9 = compute_ema(df["Close"], ema_fast_len)
    ema21 = compute_ema(df["Close"], ema_slow_len)
    st_value, st_dir = compute_supertrend(df, atr_period, atr_factor)

    signals = []
    # Track waiting states per bar
    waiting_bull = False
    waiting_bear = False
    mother_high = 0.0
    mother_low = 0.0

    for i in range(2, len(df)):
        # --- Mother candle check (previous bar) ---
        prev_high = df["High"].iloc[i - 1]
        prev_low = df["Low"].iloc[i - 1]
        prev_close = df["Close"].iloc[i - 1]
        prev_open = df["Open"].iloc[i - 1]

        mother_range = prev_high - prev_low
        mother_body = abs(prev_close - prev_open)
        mother_body_ratio = (mother_body / mother_range * 100) if mother_range > 0 else 0
        valid_mother = mother_body_ratio >= body_ratio_min

        cur_high = df["High"].iloc[i]
        cur_low = df["Low"].iloc[i]
        cur_close = df["Close"].iloc[i]

        # --- Daughter detection ---
        bull_daughter = (
            valid_mother
            and cur_low < prev_low
            and cur_close > prev_close
            and cur_close < prev_high
        )
        bear_daughter = (
            valid_mother
            and cur_high > prev_high
            and cur_close < prev_close
            and cur_close > prev_low
        )

        if bull_daughter:
            waiting_bull = True
            waiting_bear = False
            mother_high = prev_high
            mother_low = prev_low

        if bear_daughter:
            waiting_bear = True
            waiting_bull = False
            mother_high = prev_high
            mother_low = prev_low

        # --- Invalidation ---
        if waiting_bull and cur_close < mother_low:
            waiting_bull = False
        if waiting_bear and cur_close > mother_high:
            waiting_bear = False

        # --- Confirmation with SuperTrend filter ---
        st_bullish = st_dir.iloc[i] < 0
        st_bearish = st_dir.iloc[i] > 0

        if waiting_bull and cur_close > mother_high and st_bullish:
            entry = mother_high
            sl = cur_low  # daughter low
            risk = entry - sl
            if risk > 0:
                tp1 = entry + risk * tp1_rr
                tp2 = entry + risk * tp2_rr
                signals.append({
                    "symbol": "",  # filled by caller
                    "direction": "BUY",
                    "entry": round(entry, 6),
                    "sl": round(sl, 6),
                    "tp1": round(tp1, 6),
                    "tp2": round(tp2, 6),
                    "mother_high": round(mother_high, 6),
                    "mother_low": round(mother_low, 6),
                    "bar_index": i,
                    "timestamp": str(df.index[i]),
                })
            waiting_bull = False

        if waiting_bear and cur_close < mother_low and st_bearish:
            entry = mother_low
            sl = cur_high  # daughter high
            risk = sl - entry
            if risk > 0:
                tp1 = entry - risk * tp1_rr
                tp2 = entry - risk * tp2_rr
                signals.append({
                    "symbol": "",
                    "direction": "SELL",
                    "entry": round(entry, 6),
                    "sl": round(sl, 6),
                    "tp1": round(tp1, 6),
                    "tp2": round(tp2, 6),
                    "mother_high": round(mother_high, 6),
                    "mother_low": round(mother_low, 6),
                    "bar_index": i,
                    "timestamp": str(df.index[i]),
                })
            waiting_bear = False

    return signals
