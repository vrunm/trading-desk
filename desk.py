"""Prices, strategy, backtest, risk gate and paper journal. No UI code here."""
import csv
import json
import math
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

PAIRS = {"BTC/USD": "XBTUSD", "ETH/USD": "ETHUSD", "SOL/USD": "SOLUSD"}
START_CASH = 10_000.0
ROOT = Path(__file__).parent
JOURNAL = ROOT / "paper_trades.csv"
STOP_FILE = ROOT / "STOP"  # while this file exists, every order is refused
FIELDS = ["time", "pair", "side", "units", "price", "fee"]


def fetch_prices(pair):
    """Daily candles from Kraken's public API (no key). The last row is today, still forming."""
    url = f"https://api.kraken.com/0/public/OHLC?pair={PAIRS[pair]}&interval=1440"
    with urllib.request.urlopen(url, timeout=15) as response:
        data = json.load(response)
    if data["error"]:
        raise RuntimeError(", ".join(data["error"]))
    rows = next(v for k, v in data["result"].items() if k != "last")
    index = pd.to_datetime([r[0] for r in rows], unit="s")
    return pd.DataFrame(
        {"open": [float(r[1]) for r in rows], "close": [float(r[4]) for r in rows]}, index=index
    )


def signal(close, fast, slow):
    """1 = hold the coin, 0 = hold cash: fast average above slow average."""
    return (close.rolling(fast).mean() > close.rolling(slow).mean()).astype(int)


def backtest(close, fast, slow, fee_rate):
    """Equity curves (start = 1.0) for the strategy and for buy and hold, fees included.

    A signal seen at one close is held over the next day, so there is no look-ahead.
    Pass completed candles only.
    """
    position = signal(close, fast, slow).shift(1).fillna(0)[slow:]
    returns = close.pct_change()[slow:]
    trades = position.diff().abs()
    trades.iloc[0] = position.iloc[0]
    strategy = ((1 + position * returns) * (1 - trades * fee_rate)).cumprod()
    hold = (1 + returns).cumprod() * (1 - fee_rate)
    return pd.DataFrame({"strategy": strategy, "buy and hold": hold}), int(trades.sum())


def load_trades():
    if not JOURNAL.exists():
        return []
    with JOURNAL.open(newline="") as f:
        return list(csv.DictReader(f))


def save_trade(trade):
    is_new = not JOURNAL.exists()
    with JOURNAL.open("a", newline="") as f:
        writer = csv.DictWriter(f, FIELDS)
        if is_new:
            writer.writeheader()
        writer.writerow(trade)


def account(trades):
    """Replay trades into (cash, units). Each pair has its own paper account."""
    cash, units = START_CASH, 0.0
    for t in trades:
        sign = 1 if t["side"] == "buy" else -1
        units += sign * float(t["units"])
        cash -= sign * float(t["units"]) * float(t["price"]) + float(t["fee"])
    return cash, units


def check_order(side, value, price, cash, units, day_start_equity,
                max_position, max_daily_loss, fee_rate, stopped):
    """The risk gate. Returns the reason an order is refused, or None if it is allowed."""
    if stopped:
        return "Kill switch is on."
    if side not in ("buy", "sell"):
        return "Unknown side."
    if not (math.isfinite(value) and value > 0 and math.isfinite(price) and price > 0):
        return "Order value and price must be positive numbers."
    if side == "sell":
        # Selling lowers risk, so the loss and position limits do not block it.
        return "You cannot sell more than you hold." if value > units * price + 0.01 else None
    equity = cash + units * price
    if equity <= day_start_equity * (1 - max_daily_loss):
        return "Daily loss limit reached. No more buys today (UTC)."
    fee = value * fee_rate
    if value + fee > cash:
        return "Not enough cash."
    if units * price + value > max_position * (equity - fee) + 0.01:
        return f"Position would exceed {max_position:.0%} of equity."
    return None


def place_order(history, pair, side, value, price, day_open,
                max_position, max_daily_loss, fee_rate, stopped):
    """Run the gate. Returns (refusal reason, None) or (None, paper fill).

    history is every earlier trade; the caller decides where to keep it.
    """
    trades = [t for t in history if t["pair"] == pair]
    cash, units = account(trades)
    today = datetime.now(timezone.utc).date().isoformat()
    old_cash, old_units = account([t for t in trades if t["time"][:10] < today])
    reason = check_order(side, value, price, cash, units, old_cash + old_units * day_open,
                         max_position, max_daily_loss, fee_rate, stopped)
    if reason:
        return reason, None
    size = min(value / price, units) if side == "sell" else value / price
    return None, {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "pair": pair, "side": side, "units": size, "price": price,
                  "fee": size * price * fee_rate}
