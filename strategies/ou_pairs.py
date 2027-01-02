"""Walk-forward pairs trading on an Ornstein-Uhlenbeck fit of the log price spread."""
import numpy as np
import pandas as pd
import streamlit as st
from statsmodels.tsa.stattools import coint

from execution.friction import TRADING_DAYS

TRAIN, STEP = 252, 21
ENTRY, STOP = 2.0, 3.5
MAX_HALF_LIFE, P_VALUE = 30, 0.05


def delayed(close_a, close_b):
    """True when the two exchanges close at different times, so fills wait for the next day."""
    return close_a != close_b


def align(a, b):
    """Candles of two indices on the dates both traded (each exchange's own calendar date)."""
    def local(data):
        data = data[["open", "high", "low", "close"]]
        if data.index.tz is not None:
            data = data.tz_localize(None)
        return data.set_axis(data.index.normalize())
    return pd.concat([local(a), local(b)], axis=1, join="inner", keys=["a", "b"])


def stale_open(data):
    """Some index opens on Yahoo just repeat the previous close, which cannot be traded."""
    return bool(((data["open"] / data["close"].shift() - 1).abs() < 1e-5).mean() > 0.2)


def fit(log_a, log_b):
    """Cointegration test, hedge ratio and OU parameters from one training window."""
    p_value = float(coint(log_a, log_b)[1])
    beta = float(np.polyfit(log_b, log_a, 1)[0])
    spread = log_a - beta * log_b
    slope = float(np.polyfit(spread[:-1], spread[1:], 1)[0])
    half_life = np.log(2) / -np.log(slope) if 0 < slope < 1 else np.inf
    return {"p": p_value, "beta": beta, "mean": float(spread.mean()),
            "std": float(spread.std(ddof=1)), "half_life": float(half_life),
            "tradable": bool(p_value < P_VALUE and half_life <= MAX_HALF_LIFE)}


def walk_forward(prices):
    """Decide the position at each close, using only earlier days to calibrate.

    Position +1 is long the spread (long A, short beta x B), -1 the opposite.
    Returns one row per out-of-sample day.
    """
    log_a = np.log(prices["a"]["close"].to_numpy())
    log_b = np.log(prices["b"]["close"].to_numpy())
    position, frozen, blocked, model = 0, None, False, None
    rows = []
    for t in range(TRAIN, len(prices)):
        if (t - TRAIN) % STEP == 0:
            model = fit(log_a[t - TRAIN:t], log_b[t - TRAIN:t])
            if position and model["p"] > P_VALUE:
                position = 0
        use = frozen if position else model  # an open trade keeps the figures it was entered on
        z = (log_a[t] - use["beta"] * log_b[t] - use["mean"]) / use["std"]
        if position:
            if abs(z) > STOP:
                position, blocked = 0, True
            elif position * z >= 0:  # back at, or through, zero
                position = 0
        else:
            z = (log_a[t] - model["beta"] * log_b[t] - model["mean"]) / model["std"]
            if abs(z) < ENTRY:
                blocked = False
            elif model["tradable"] and not blocked and abs(z) <= STOP:
                position, frozen = (-1 if z > 0 else 1), model
        beta = (frozen if position else model)["beta"]
        gross = 1 + abs(beta)
        rows.append({"date": prices.index[t], "z": z, "position": position,
                     "weight_a": position / gross, "weight_b": -position * beta / gross,
                     "half_life": model["half_life"], "p_value": model["p"],
                     "beta": model["beta"]})
    return pd.DataFrame(rows).set_index("date")


def returns(prices, run, friction, spreads, wait):
    """Daily net return of the decided weights, gross exposure 1 while a trade is on.

    With wait, a decision made at one close is filled on the next day, at that day's open (or its
    close, where the open is stale or not positive). Otherwise it is filled at the close it was made on.
    """
    total = pd.Series(0.0, index=prices.index)
    traded = pd.Series(0.0, index=prices.index)
    for leg, base in zip(("a", "b"), spreads):
        data = prices[leg]
        decided = run[f"weight_{leg}"].reindex(prices.index).fillna(0.0)
        new, old = decided.shift(1).fillna(0.0), decided.shift(2).fillna(0.0)
        before = data["close"].shift()
        # Slippage uses the range of the day before the fill (or the fill day's, for a close fill).
        slip = friction.slip(data["high"], data["low"], data["close"], base)
        if wait:
            # A stale or non-positive (Yahoo glitch) open cannot be traded: use that day's close.
            opens = data["open"].where((data["open"] > 0) & (not stale_open(data)))
            fill = opens.fillna(data["close"])
            gain = old * (fill / before - 1) + new * (data["close"] / fill - 1)
            cost = (new - old).abs() * (friction.fee_rate + slip.shift().fillna(0.0))
            held = new.where(opens.notna(), old)  # what is held for most of the day
        else:
            gain = new * (data["close"] / before - 1)
            cost = (decided - new).abs() * (friction.fee_rate + slip)
            held = new
        borrow = (-held).clip(lower=0) * friction.borrow_rate / TRADING_DAYS
        total += gain.fillna(0.0) - cost - borrow
        traded += cost + borrow
    return pd.DataFrame({"net": total, "cost": traded}).loc[run.index]


def rolling_correlation(prices, window=60):
    """Correlation of the two indices' daily returns over the last window shared days."""
    return prices["a"]["close"].pct_change().rolling(window).corr(prices["b"]["close"].pct_change())


@st.cache_data(show_spinner="Walking forward...")
def run_pair(a, b):
    """Align two candle tables and walk forward. Returns (aligned prices, decisions)."""
    prices = align(a, b)
    if len(prices) <= TRAIN + STEP:
        raise ValueError("not enough days on which both indices traded")
    return prices, walk_forward(prices)
