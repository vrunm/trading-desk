"""Risk and return figures for a daily equity curve, in the spirit of GS Quant's time-series functions."""
import math

import numpy as np
import pandas as pd

from execution.friction import TRADING_DAYS

DECAY = 0.94  # weight of each day against the next one (the RiskMetrics daily figure)


def daily_returns(curve):
    """Returns of an equity curve that started at 1.0 the day before its first row."""
    values = np.r_[1.0, np.asarray(curve, dtype=float)]
    return values[1:] / values[:-1] - 1


def measures(curve, benchmark, rate):
    """Figures for curve. rate is the yearly cash rate, benchmark a curve over the same days.

    A figure that cannot be worked out (too few days, or nothing ever moved) is NaN.
    """
    returns, market = daily_returns(curve), daily_returns(benchmark)
    values = np.r_[1.0, np.asarray(curve, dtype=float)]
    days = len(returns)
    spread = float(returns.std(ddof=1)) if days > 1 else math.nan
    market_spread = float(market.std(ddof=1)) if days > 1 else math.nan
    volatility = spread * math.sqrt(TRADING_DAYS)
    # recent days weigh more; the mean return is taken as zero
    recent = (math.sqrt(pd.Series(returns ** 2).ewm(alpha=1 - DECAY).mean().iloc[-1] * TRADING_DAYS)
              if days > 1 else math.nan)
    worst = np.sort(returns)[:math.ceil(days * 0.05)]  # the worst 5% of days, at least one
    return {
        "annual return": float(values[-1] ** (TRADING_DAYS / days) - 1),
        "volatility": volatility,
        "EWMA volatility": recent,
        "Sharpe": ((float(returns.mean()) * TRADING_DAYS - rate) / volatility
                   if volatility > 1e-9 else math.nan),
        "max drawdown": float((values / np.maximum.accumulate(values) - 1).min()),
        "1-day VaR 95%": max(-float(np.quantile(returns, 0.05)), 0.0),
        "expected shortfall 95%": max(-float(worst.mean()), 0.0),
        "beta": (float(np.cov(returns, market)[0, 1]) / market_spread ** 2
                 if market_spread > 1e-9 else math.nan),
    }
