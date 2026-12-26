"""Moving average crossover: signal, backtest and the settings surface."""
import pandas as pd
import streamlit as st

from execution.friction import TRADING_DAYS

FAST_GRID, SLOW_GRID = range(5, 51, 5), range(60, 201, 10)


def signal(close, fast, slow):
    """1 = hold the index, 0 = hold cash: fast average above slow average.

    close is a Series, or a DataFrame with one price path per column.
    """
    return (close.rolling(fast).mean() > close.rolling(slow).mean()).astype(int)


def backtest(close, fast, slow, fee_rate, slip=None, leverage=1.0, financing=0.0):
    """Equity curves (start = 1.0) for the strategy and for buy and hold, costs included.

    A signal seen at one close is held over the next day, so there is no look-ahead.
    slip is a Series of the share lost to slippage on a fill at each day's close.
    financing is the yearly rate on the part above 1x. Pass completed candles only.
    """
    position = signal(close, fast, slow).shift(1).fillna(0)[slow:]
    returns = close.pct_change()[slow:]
    trades = position.diff().abs()
    trades.iloc[0] = position.iloc[0]
    slip = close * 0.0 if slip is None else slip
    cost = fee_rate + slip.shift(1).fillna(0)[slow:]  # filled at the close before the day held
    daily = position * (leverage * returns - max(leverage - 1, 0) * financing / TRADING_DAYS)
    strategy = ((1 + daily).clip(lower=0) * (1 - trades * leverage * cost)).cumprod()
    hold = (1 + returns).cumprod() * (1 - cost.iloc[0])
    return pd.DataFrame({"strategy": strategy, "buy and hold": hold}), int(trades.sum())


@st.cache_data(show_spinner="Testing settings...")
def settings_surface(close, fee_rate, slip=None, leverage=1.0, financing=0.0):
    """Strategy return for each pair of averages (rows: slow, columns: fast).

    Every cell starts on the same date, so the returns can be compared.
    """
    longest = max(SLOW_GRID)

    def total(fast, slow):
        start = longest - slow
        cut = None if slip is None else slip.iloc[start:]
        curves, _ = backtest(close.iloc[start:], fast, slow, fee_rate, cut, leverage, financing)
        return curves["strategy"].iloc[-1] - 1

    return pd.DataFrame([[total(fast, slow) for fast in FAST_GRID] for slow in SLOW_GRID],
                        index=list(SLOW_GRID), columns=list(FAST_GRID))
