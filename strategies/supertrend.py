"""Supertrend: a trend-following stop set a multiple of the average true range from the price."""
import pandas as pd

from quant.indicators import atr
from strategies import engine


def signal(data, window, multiplier):
    """1 = hold the index, 0 = hold cash, from candles with high, low and close.

    The upper band only moves down and the lower band only moves up, until a close has passed
    through it. A close above the upper band turns the trend up, a close below the lower band
    turns it down. It starts down (cash).
    """
    middle = (data["high"] + data["low"]) / 2
    spread = multiplier * atr(data["high"], data["low"], data["close"], window)
    upper = lower = before = None
    held, wanted = 0, []
    for close, mid, reach in zip(data["close"], middle, spread):
        if pd.notna(reach):
            high_band, low_band = mid + reach, mid - reach
            if upper is None or high_band < upper or before > upper:
                upper = high_band
            if lower is None or low_band > lower or before < lower:
                lower = low_band
            if close > upper:
                held = 1
            elif close < lower:
                held = 0
        before = close
        wanted.append(held)
    return pd.Series(wanted, index=data.index)


def backtest(data, window, multiplier, start, fee_rate, slip=None, leverage=1.0, financing=0.0):
    """Against buy and hold from row start on. Pass completed candles only."""
    return engine.run(data["close"], signal(data, window, multiplier), start, fee_rate, slip,
                      leverage, financing)
