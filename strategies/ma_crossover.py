"""Moving average crossover: signal, backtest and the settings surface."""
import pandas as pd
import streamlit as st

from strategies import engine

FAST_GRID, SLOW_GRID = range(5, 51, 5), range(60, 201, 10)


def signal(close, fast, slow):
    """1 = hold the index, 0 = hold cash: fast average above slow average.

    close is a Series, or a DataFrame with one price path per column.
    """
    return (close.rolling(fast).mean() > close.rolling(slow).mean()).astype(int)


def backtest(close, fast, slow, fee_rate, slip=None, leverage=1.0, financing=0.0):
    """Crossover against buy and hold from row slow on. Pass completed candles only."""
    return engine.run(close, signal(close, fast, slow), slow, fee_rate, slip, leverage, financing)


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
