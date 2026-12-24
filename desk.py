"""Prices, strategy, backtest, risk gate and paper journal. No UI code here."""
import csv
import math
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf

INDICES = {
    "S&P 500": "^GSPC", "Dow Jones": "^DJI", "Nasdaq Composite": "^IXIC", "NYSE Composite": "^NYA",
    "Russell 2000": "^RUT", "TSX Composite (Canada)": "^GSPTSE", "Bovespa (Brazil)": "^BVSP",
    "FTSE 100 (UK)": "^FTSE", "DAX (Germany)": "^GDAXI", "CAC 40 (France)": "^FCHI",
    "Euro Stoxx 50": "^STOXX50E", "SMI (Switzerland)": "^SSMI",
    "BSE Sensex (India)": "^BSESN", "Nifty 50 (India)": "^NSEI", "STI (Singapore)": "^STI",
    "Nikkei 225 (Japan)": "^N225", "Hang Seng (Hong Kong)": "^HSI", "Shanghai Composite": "000001.SS",
    "KOSPI (South Korea)": "^KS11", "ASX 200 (Australia)": "^AXJO", "TAIEX (Taiwan)": "^TWII",
}
START_CASH = 10_000.0
ROOT = Path(__file__).parent
JOURNAL = ROOT / "paper_trades.csv"
STOP_FILE = ROOT / "STOP"  # while this file exists, every order is refused
FIELDS = ["time", "pair", "side", "units", "price", "fee"]


def fetch_prices(symbol):
    """Five years of daily candles from Yahoo Finance (no key). Raises when nothing comes back."""
    data = yf.Ticker(symbol).history(period="5y", auto_adjust=True, timeout=15)
    if data.empty:
        raise ValueError("no price history came back")
    return data.rename(columns=str.lower)[["open", "close"]].dropna()


def completed_closes(data, now=None):
    """Closes without today's candle (exchange date), which may still be forming."""
    exchange = data.index.tz or timezone.utc
    today = (now or datetime.now(timezone.utc)).astimezone(exchange).date()
    return data["close"][data.index.date < today]


def day_open(data, now=None):
    """The open used to value holdings at the start of the UTC day, for the daily loss limit.

    With no candle dated today (weekend, holiday, before the open) the market has not moved today,
    so the latest price is the baseline, not an earlier day's open.
    """
    today = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    column = "open" if data.index[-1].date() == today else "close"
    return float(data[column].iloc[-1])


def signal(close, fast, slow):
    """1 = hold the index, 0 = hold cash: fast average above slow average."""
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
    """Replay trades into (cash, units). Each index has its own paper account."""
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
