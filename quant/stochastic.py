"""Monte Carlo stress test: calibrate, simulate GBM or Merton jump-diffusion, replay the strategy."""
import numpy as np
import pandas as pd

from execution.friction import TRADING_DAYS
from risk.gate import daily_loss_hit, drawdown_hit
from strategies.ma_crossover import signal

DT = 1 / TRADING_DAYS


def calibrate(close):
    """Yearly drift, volatility and jump figures from the last 252 daily log returns."""
    returns = np.diff(np.log(np.asarray(close, dtype=float)[-TRADING_DAYS - 1:]))
    jumps = np.abs(returns - returns.mean()) > 3 * returns.std(ddof=1)
    calm = returns[~jumps]
    big = returns[jumps]
    lam = len(big) / len(returns) * TRADING_DAYS
    jump_mean = float(big.mean()) if len(big) else 0.0
    jump_vol = float(big.std(ddof=1)) if len(big) > 1 else 0.0
    sigma = float(calm.std(ddof=1) * np.sqrt(TRADING_DAYS))
    mean = float(returns.mean() * TRADING_DAYS)  # yearly mean log return, jumps included
    k = np.exp(jump_mean + jump_vol ** 2 / 2) - 1
    return {"mu": mean + sigma ** 2 / 2 + lam * (k - jump_mean), "sigma": sigma,
            "lambda": float(lam), "jump_mean": jump_mean, "jump_vol": jump_vol,
            "mean_log": mean, "gbm_sigma": float(returns.std(ddof=1) * np.sqrt(TRADING_DAYS))}


def simulate(fit, start, jumps=True, paths=1000, days=TRADING_DAYS, seed=7):
    """A (days, paths) array of prices after start."""
    rng = np.random.default_rng(seed)
    if jumps:
        sigma, lam = fit["sigma"], fit["lambda"]
        k = np.exp(fit["jump_mean"] + fit["jump_vol"] ** 2 / 2) - 1
        drift = fit["mu"] - sigma ** 2 / 2 - lam * k
    else:
        sigma, lam = fit["gbm_sigma"], 0.0
        drift = fit["mean_log"]
    steps = drift * DT + sigma * np.sqrt(DT) * rng.standard_normal((days, paths))
    if lam:
        count = rng.poisson(lam * DT, (days, paths))
        steps += (count * fit["jump_mean"]
                  + np.sqrt(count) * fit["jump_vol"] * rng.standard_normal((days, paths)))
    return start * np.exp(steps.cumsum(axis=0))


def replay(history, simulated, fast, slow, size, cost, financing,
           max_daily_loss, max_drawdown):
    """Run the crossover and the risk gate along every path at once.

    history gives the real closes that warm up the averages. size is the position as a share of
    equity, cost the fee plus slippage per unit traded.
    """
    days, paths = simulated.shape
    warm = np.asarray(history, dtype=float)[-slow - 1:]
    prices = np.vstack([np.repeat(warm[:, None], paths, axis=1), simulated])
    want = signal(pd.DataFrame(prices), fast, slow).to_numpy().astype(bool)[len(warm) - 1:-1]
    returns = prices[len(warm):] / prices[len(warm) - 1:-1] - 1

    equity, peak = np.ones(paths), np.ones(paths)
    held = np.zeros(paths, dtype=bool)
    locked = np.zeros(paths, dtype=bool)
    loss_days = np.zeros(paths)
    worst = np.zeros(paths)
    for day in range(days):
        start = equity.copy()
        now_held = want[day] & (held | ~locked)  # after a breach: keep or close, never open
        equity = equity * (1 - (now_held != held) * size * cost)
        carry = max(size - 1, 0) * financing * DT
        equity = np.maximum(equity * (1 + now_held * (size * returns[day] - carry)), 0)
        held = now_held
        loss_days += held & daily_loss_hit(equity, start, max_daily_loss)
        peak = np.maximum(peak, equity)
        worst = np.minimum(worst, equity / peak - 1)
        locked |= drawdown_hit(equity, peak, max_drawdown)
    return {"equity": equity, "breach_share": float(locked.mean()),
            "loss_hit_share": float((loss_days > 0).mean()), "loss_days": float(loss_days.mean()),
            "drawdown_95": float(np.quantile(-worst, 0.95))}
