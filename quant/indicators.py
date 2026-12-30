"""Indicators: RSI, MACD and average true range."""
import numpy as np
import pandas as pd


def wilder(moves, window):
    """Wilder's smoothing. The first value is the plain mean of the first window values."""
    seeded = moves.copy()
    seeded.iloc[:window - 1] = np.nan
    if len(moves) >= window:
        seeded.iloc[window - 1] = moves.iloc[:window].mean()
    else:
        seeded[:] = np.nan
    return seeded.ewm(alpha=1 / window, adjust=False).mean()


def atr(high, low, close, window=10):
    """Average true range. The true range needs a previous close, so it starts on the second day."""
    before = close.shift()
    ranges = pd.concat([high - low, (high - before).abs(), (low - before).abs()], axis=1)
    return wilder(ranges.max(axis=1).iloc[1:], window).reindex(close.index)


def rsi(close, window=14):
    """Wilder's relative strength index, 0 to 100.

    The first averages are plain means of the first window changes. NaN before that, and
    while the price has never moved.
    """
    change = close.diff().iloc[1:]

    gain = wilder(change.clip(lower=0), window)
    loss = wilder(-change.clip(upper=0), window)
    return (100 * gain / (gain + loss)).reindex(close.index)


def macd(close, fast=12, slow=26, smooth=9):
    """(MACD line, signal line). Each exponential average starts at the first value."""
    def average(series, span):
        return series.ewm(span=span, adjust=False).mean()

    line = average(close, fast) - average(close, slow)
    return line, average(line, smooth)
