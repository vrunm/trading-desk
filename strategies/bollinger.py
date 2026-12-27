"""Bollinger band mean reversion: buy below the lower band, sell back at the middle."""
import numpy as np
import pandas as pd

from strategies import engine


def bands(close, window, width):
    """(lower, middle, upper). The deviation is over the window itself (ddof=0), as Bollinger uses."""
    middle = close.rolling(window).mean()
    spread = width * close.rolling(window).std(ddof=0)
    return middle - spread, middle, middle + spread


def signal(close, window, width):
    """1 = hold the index, 0 = hold cash.

    Enter on a close below the lower band, stay in until a close at or above the middle.
    """
    lower, middle, _ = bands(close, window, width)
    events = pd.Series(np.nan, index=close.index)
    events[close < lower] = 1.0
    events[close >= middle] = 0.0
    return events.ffill().fillna(0).astype(int)


def backtest(close, window, width, start, fee_rate, slip=None, leverage=1.0, financing=0.0):
    """Against buy and hold from row start on. Pass completed candles only."""
    return engine.run(close, signal(close, window, width), start, fee_rate, slip, leverage,
                      financing)
