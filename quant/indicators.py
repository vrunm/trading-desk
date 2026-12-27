"""Chart indicators: RSI and MACD."""
import numpy as np


def rsi(close, window=14):
    """Wilder's relative strength index, 0 to 100.

    The first averages are plain means of the first window changes. NaN before that, and
    while the price has never moved.
    """
    change = close.diff().iloc[1:]

    def wilder(moves):
        seeded = moves.copy()
        seeded.iloc[:window - 1] = np.nan
        if len(moves) >= window:
            seeded.iloc[window - 1] = moves.iloc[:window].mean()
        else:
            seeded[:] = np.nan
        return seeded.ewm(alpha=1 / window, adjust=False).mean()

    gain, loss = wilder(change.clip(lower=0)), wilder(-change.clip(upper=0))
    return (100 * gain / (gain + loss)).reindex(close.index)


def macd(close, fast=12, slow=26, smooth=9):
    """(MACD line, signal line). Each exponential average starts at the first value."""
    def average(series, span):
        return series.ewm(span=span, adjust=False).mean()

    line = average(close, fast) - average(close, slow)
    return line, average(line, smooth)
