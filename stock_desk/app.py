"""Paper trading desk for US stocks and world stock indices. The strategy and risk gate are shared with the desk in ../desk.py."""
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
import yfinance as yf

sys.path.append(str(Path(__file__).resolve().parent.parent))
import desk  # noqa: E402

TICKERS = ["ABBV", "GOOGL", "KO", "COST", "MA", "MRK", "META", "MSFT", "PEP", "PFE"]
INDICES = {
    "S&P 500": "^GSPC", "Dow Jones": "^DJI", "Nasdaq Composite": "^IXIC", "NYSE Composite": "^NYA",
    "Russell 2000": "^RUT", "TSX Composite (Canada)": "^GSPTSE", "Bovespa (Brazil)": "^BVSP",
    "FTSE 100 (UK)": "^FTSE", "DAX (Germany)": "^GDAXI", "CAC 40 (France)": "^FCHI",
    "Euro Stoxx 50": "^STOXX50E", "SMI (Switzerland)": "^SSMI",
    "BSE Sensex (India)": "^BSESN", "Nifty 50 (India)": "^NSEI", "STI (Singapore)": "^STI",
    "Nikkei 225 (Japan)": "^N225", "Hang Seng (Hong Kong)": "^HSI", "Shanghai Composite": "000001.SS",
    "KOSPI (South Korea)": "^KS11", "ASX 200 (Australia)": "^AXJO", "TAIEX (Taiwan)": "^TWII",
}
NAMES = {symbol: name for name, symbol in INDICES.items()}


def completed_closes(data, now=None):
    """Closes without today's candle (exchange date), which may still be forming."""
    exchange = data.index.tz or ZoneInfo("America/New_York")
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


@st.cache_data(ttl=60, show_spinner="Loading prices...")
def prices(ticker):
    """Five years of daily candles. Raises when Yahoo returns nothing, so a failure is not cached."""
    data = yf.Ticker(ticker).history(period="5y", auto_adjust=True, timeout=15)
    if data.empty:
        raise ValueError("no price history came back")
    return data.rename(columns=str.lower)[["open", "close"]].dropna()


def app():
    st.set_page_config(page_title="Stock and Index Paper Desk", layout="wide")
    st.title("Stock and Index Paper Desk")
    st.caption("Paper trading only: no real money, no API keys. Research and education, not financial advice.")
    # Trades and the kill switch live in this browser session only.
    st.session_state.setdefault("trades", [])

    with st.sidebar:
        ticker = st.selectbox("Stock or index", TICKERS + list(NAMES), format_func=lambda s: NAMES.get(s, s))
        st.subheader("Strategy")
        fast = st.slider("Fast average (days)", 5, 50, 20)
        slow = st.slider("Slow average (days)", 60, 200, 100)
        fee_rate = st.number_input("Fee per trade (%)", 0.0, 2.0, 0.05, 0.05) / 100
        st.subheader("Risk limits")
        max_position = st.slider("Max position (% of equity)", 5, 100, 25) / 100
        max_daily_loss = st.slider("Max daily loss (%)", 1, 20, 3) / 100
        stop = st.toggle("Kill switch")

    try:
        data = prices(ticker)
    except Exception as error:  # Yahoo is unofficial and can fail or rate limit
        st.error(f"Could not load prices from Yahoo Finance: {error}")
        return

    price = float(data["close"].iloc[-1])
    closed = completed_closes(data)
    if len(closed) <= slow + 1:
        st.error("Not enough price history for these averages.")
        return
    long_now = bool(desk.signal(closed, fast, slow).iloc[-1])

    is_index = ticker in NAMES
    name = NAMES.get(ticker, ticker)
    unit = "units" if is_index else "shares"
    left, right = st.columns(2)
    left.metric(f"{name} {'level (points)' if is_index else 'last price'}",
                f"{price:,.2f}" if is_index else f"${price:,.2f}")
    right.caption("Signal (last completed day)")
    held = "Hold index" if is_index else "Hold stock"
    right.subheader(f":green[{held}]" if long_now else ":red[Hold cash]")
    if is_index:
        st.caption("An index cannot be bought directly; real trades use a fund or future. "
                   "This paper account applies the index's percentage moves to USD and ignores exchange rates.")
    st.caption(f"Price date: {data.index[-1]:%d %b %Y}. Yahoo Finance, may be delayed. Paper orders fill at "
               "this price, even when the market is closed.")

    backtest_tab, trade_tab = st.tabs(["Backtest", "Paper trade"])

    with backtest_tab:
        curves, count = desk.backtest(closed, fast, slow, fee_rate)
        a, b, c = st.columns(3)
        gap = curves["strategy"].iloc[-1] - curves["buy and hold"].iloc[-1]
        a.metric("Strategy return", f"{curves['strategy'].iloc[-1] - 1:+.1%}", f"{gap * 100:+.1f} pts vs buy and hold")
        b.metric("Buy and hold return", f"{curves['buy and hold'].iloc[-1] - 1:+.1%}")
        drawdown = (curves["strategy"] / curves["strategy"].cummax().clip(lower=1) - 1).min()
        c.metric("Strategy worst drop", f"{drawdown:.1%}")
        st.line_chart(curves, color=["#FB8B1E", "#0068FF"])  # strategy, buy and hold
        st.caption(f"{len(curves)} days, {count} trades, 100% invested when in the market. "
                   "Past results do not predict future results.")

    with trade_tab:
        history = [t for t in st.session_state.trades if t["pair"] == ticker]
        cash, shares = desk.account(history)
        a, b, c = st.columns(3)
        a.metric("Equity", f"${cash + shares * price:,.2f}")
        b.metric("Cash", f"${cash:,.2f}")
        c.metric("Holding", f"{shares:.6f} {unit}")

        with st.form("order"):
            side = st.radio("Side", ["buy", "sell"], horizontal=True)
            value = st.number_input("Order value (USD)", 0.0, value=500.0, step=100.0)
            sell_all = st.checkbox("Sell everything I hold (sell only)")
            if st.form_submit_button("Place paper order"):
                if side == "sell" and sell_all:
                    value = shares * price
                reason, trade = desk.place_order(
                    st.session_state.trades, ticker, side, value, price, day_open(data),
                    max_position, max_daily_loss, fee_rate, stop)
                if reason:
                    st.error(f"Refused: {reason}")
                else:
                    st.session_state.trades.append(trade)
                    st.session_state.filled = f"Paper {side} of ${value:,.2f} {name} recorded."
                    st.rerun()
        if "filled" in st.session_state:
            st.success(st.session_state.pop("filled"))

        st.caption("Each stock and index has its own $10,000 account. Trades last until you close or reload this page.")
        if history:
            st.dataframe(pd.DataFrame(history), hide_index=True)


if __name__ == "__main__":
    app()
