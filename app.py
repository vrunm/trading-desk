"""Index Paper Desk: a single-file Streamlit app for paper trading world stock indices."""
import csv
import math
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import streamlit as st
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


@st.cache_data(ttl=60, show_spinner="Loading prices...")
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


# --- Streamlit screen ---

def main():
    st.set_page_config(page_title="Index Paper Desk", layout="wide")
    st.title("Index Paper Desk")
    st.caption("Paper trading only: no real money, no API keys. Research and education, not financial advice.")

    # By default trades and the kill switch live in this browser session, so visitors to a
    # hosted copy never see each other. DESK_SAVE=1 keeps them on disk for local use.
    SAVE = os.environ.get("DESK_SAVE") == "1"
    if "trades" not in st.session_state:
        st.session_state.trades = []

    def set_stop():
        if not SAVE:
            return
        if st.session_state.stop:
            STOP_FILE.touch()
        else:
            STOP_FILE.unlink(missing_ok=True)

    with st.sidebar:
        name = st.selectbox("Index", list(INDICES))
        st.subheader("Strategy")
        fast = st.slider("Fast average (days)", 5, 50, 20)
        slow = st.slider("Slow average (days)", 60, 200, 100)
        fee_rate = st.number_input("Fee per trade (%)", 0.0, 2.0, 0.05, 0.05) / 100
        st.subheader("Risk limits")
        max_position = st.slider("Max position (% of equity)", 5, 100, 25) / 100
        max_daily_loss = st.slider("Max daily loss (%)", 1, 20, 3) / 100
        if SAVE:
            st.session_state.stop = STOP_FILE.exists()
        stop = st.toggle("Kill switch", key="stop", on_change=set_stop)

    symbol = INDICES[name]

    try:
        data = fetch_prices(symbol)
    except Exception as error:  # Yahoo is unofficial and can fail or rate limit
        st.error(f"Could not load prices from Yahoo Finance: {error}")
        st.stop()

    price = float(data["close"].iloc[-1])
    closed = completed_closes(data)
    if len(closed) <= slow + 1:
        st.error("Not enough price history for these averages.")
        st.stop()
    long_now = bool(signal(closed, fast, slow).iloc[-1])

    left, right = st.columns(2)
    left.metric(f"{name} level (points)", f"{price:,.2f}")
    right.caption("Signal (last completed day)")
    right.subheader(":green[Hold index]" if long_now else ":red[Hold cash]")

    st.caption(f"Price date: {data.index[-1]:%d %b %Y}. Yahoo Finance, may be delayed. Paper orders fill at "
               "this level, even when the market is closed.")
    st.caption("An index cannot be bought directly; real trades use a fund or future. "
               "This paper account applies the index's percentage moves to USD and ignores exchange rates.")

    backtest_tab, trade_tab = st.tabs(["Backtest", "Paper trade"])

    with backtest_tab:
        curves, trades = backtest(closed, fast, slow, fee_rate)
        a, b, c = st.columns(3)
        gap = curves["strategy"].iloc[-1] - curves["buy and hold"].iloc[-1]
        a.metric("Strategy return", f"{curves['strategy'].iloc[-1] - 1:+.1%}", f"{gap * 100:+.1f} pts vs buy and hold")
        b.metric("Buy and hold return", f"{curves['buy and hold'].iloc[-1] - 1:+.1%}")
        drawdown = (curves["strategy"] / curves["strategy"].cummax().clip(lower=1) - 1).min()
        c.metric("Strategy worst drop", f"{drawdown:.1%}")
        st.line_chart(curves, color=["#FB8B1E", "#0068FF"])  # strategy, buy and hold
        st.caption(f"{len(curves)} days, {trades} trades, 100% invested when in the market. "
                   "Past results do not predict future results, and trying many settings "
                   "until one looks good is overfitting.")

    with trade_tab:
        everything = load_trades() if SAVE else st.session_state.trades
        history = [t for t in everything if t["pair"] == symbol]
        cash, units = account(history)
        a, b, c = st.columns(3)
        a.metric("Equity", f"${cash + units * price:,.2f}")
        b.metric("Cash", f"${cash:,.2f}")
        c.metric("Holding", f"{units:.6f} units")

        with st.form("order"):
            side = st.radio("Side", ["buy", "sell"], horizontal=True)
            value = st.number_input("Order value (USD)", 0.0, value=500.0, step=100.0)
            sell_all = st.checkbox("Sell everything I hold (sell only)")
            if st.form_submit_button("Place paper order"):
                if side == "sell" and sell_all:
                    value = units * price
                reason, trade = place_order(
                    everything, symbol, side, value, price, day_open(data),
                    max_position, max_daily_loss, fee_rate, stop)
                if reason:
                    st.error(f"Refused: {reason}")
                else:
                    if SAVE:
                        save_trade(trade)
                    else:
                        st.session_state.trades.append(trade)
                    st.session_state.filled = f"Paper {side} of ${value:,.2f} {name} recorded."
                    st.rerun()
        if "filled" in st.session_state:
            st.success(st.session_state.pop("filled"))

        if not SAVE:
            st.caption("Trades last until you close or reload this page.")
        if history:
            st.dataframe(pd.DataFrame(history).rename(columns={"pair": "symbol"}), hide_index=True)


if __name__ == "__main__":
    main()
