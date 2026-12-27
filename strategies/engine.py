"""The backtest shared by every single-index strategy: next-day holding, costs and leverage."""
import pandas as pd

from execution.friction import TRADING_DAYS


def run(close, wanted, start, fee_rate, slip=None, leverage=1.0, financing=0.0):
    """Equity curves (start = 1.0) from row start on, for a strategy and for buy and hold.

    wanted is 1 (hold) or 0 (cash) as decided at each close. It is held over the next day, so
    there is no look-ahead. slip is a Series of the share lost to slippage on a fill at each
    day's close. financing is the yearly rate on the part above 1x. Returns (curves, trades).
    """
    position = wanted.shift(1).fillna(0)[start:]
    returns = close.pct_change()[start:]
    trades = position.diff().abs()
    trades.iloc[0] = position.iloc[0]
    slip = close * 0.0 if slip is None else slip
    cost = fee_rate + slip.shift(1).fillna(0)[start:]  # filled at the close before the day held
    daily = position * (leverage * returns - max(leverage - 1, 0) * financing / TRADING_DAYS)
    strategy = ((1 + daily).clip(lower=0) * (1 - trades * leverage * cost)).cumprod()
    hold = (1 + returns).cumprod() * (1 - cost.iloc[0])
    return pd.DataFrame({"strategy": strategy, "buy and hold": hold}), int(trades.sum())
