import os

import pandas as pd
import streamlit as st

import desk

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
        desk.STOP_FILE.touch()
    else:
        desk.STOP_FILE.unlink(missing_ok=True)


with st.sidebar:
    name = st.selectbox("Index", list(desk.INDICES))
    st.subheader("Strategy")
    fast = st.slider("Fast average (days)", 5, 50, 20)
    slow = st.slider("Slow average (days)", 60, 200, 100)
    fee_rate = st.number_input("Fee per trade (%)", 0.0, 2.0, 0.05, 0.05) / 100
    st.subheader("Risk limits")
    max_position = st.slider("Max position (% of equity)", 5, 100, 25) / 100
    max_daily_loss = st.slider("Max daily loss (%)", 1, 20, 3) / 100
    if SAVE:
        st.session_state.stop = desk.STOP_FILE.exists()
    stop = st.toggle("Kill switch", key="stop", on_change=set_stop)

symbol = desk.INDICES[name]


@st.cache_data(ttl=60, show_spinner="Loading prices...")
def prices(symbol):
    return desk.fetch_prices(symbol)


try:
    data = prices(symbol)
except Exception as error:  # Yahoo is unofficial and can fail or rate limit
    st.error(f"Could not load prices from Yahoo Finance: {error}")
    st.stop()

price = float(data["close"].iloc[-1])
closed = desk.completed_closes(data)
if len(closed) <= slow + 1:
    st.error("Not enough price history for these averages.")
    st.stop()
long_now = bool(desk.signal(closed, fast, slow).iloc[-1])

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
    curves, trades = desk.backtest(closed, fast, slow, fee_rate)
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
    everything = desk.load_trades() if SAVE else st.session_state.trades
    history = [t for t in everything if t["pair"] == symbol]
    cash, units = desk.account(history)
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
            reason, trade = desk.place_order(
                everything, symbol, side, value, price, desk.day_open(data),
                max_position, max_daily_loss, fee_rate, stop)
            if reason:
                st.error(f"Refused: {reason}")
            else:
                if SAVE:
                    desk.save_trade(trade)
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
