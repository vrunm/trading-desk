"""Time-series momentum: hold while the index is above where it was lookback days ago."""
from strategies import engine


def signal(close, lookback):
    """1 = hold the index, 0 = hold cash. Cash until lookback days of history exist."""
    return (close > close.shift(lookback)).astype(int)


def backtest(close, lookback, start, fee_rate, slip=None, leverage=1.0, financing=0.0):
    """Against buy and hold from row start on. Pass completed candles only."""
    return engine.run(close, signal(close, lookback), start, fee_rate, slip, leverage, financing)
