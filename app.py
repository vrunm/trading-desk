"""Index Paper Desk: a single-file Streamlit app for paper trading world stock indices."""
import csv
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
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
UP, DOWN, BLUE, ORANGE = "#089981", "#F23645", "#2962FF", "#FF9800"
FAST_GRID, SLOW_GRID = range(5, 51, 5), range(60, 201, 10)
LWC_URL = "https://unpkg.com/lightweight-charts@5.4.0/dist/lightweight-charts.standalone.production.js"
LWC_HASH = "sha384-oqMcaI4Wk8y8LxBb5ZeIshGgv++WObZxJFlX2Q4YR6G15wDLNptTLuNelkiGmQzX"


@st.cache_data(ttl=60, show_spinner="Loading prices...")
def fetch_prices(symbol):
    """Five years of daily candles from Yahoo Finance (no key). Raises when nothing comes back."""
    data = yf.Ticker(symbol).history(period="5y", auto_adjust=True, timeout=15)
    if data.empty:
        raise ValueError("no price history came back")
    data = data.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
    data = data.dropna(subset=["open", "high", "low", "close"]).fillna({"volume": 0})
    # Yahoo sometimes repeats the latest day; the candle chart needs one row per date.
    return data[~data.index.normalize().duplicated(keep="last")]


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


def candle_series(data, fast, slow):
    """Candles and moving averages as lists for the chart. Averages use completed candles only."""
    days = data.index.strftime("%Y-%m-%d")
    candles = [{"time": day, "open": o, "high": h, "low": low, "close": c} for day, o, h, low, c
               in zip(days, data["open"], data["high"], data["low"], data["close"])]
    closed = completed_closes(data)
    averages = [[{"time": day, "value": value} for day, value
                 in zip(closed.index.strftime("%Y-%m-%d"), closed.rolling(window).mean())
                 if not math.isnan(value)]
                for window in (fast, slow)]
    return candles, averages


def chart_html(data, fast, slow):
    """A TradingView Lightweight Charts page: candles with the two moving averages."""
    candles, (fast_line, slow_line) = candle_series(data, fast, slow)
    values = json.dumps({"candles": candles, "fast": fast_line, "slow": slow_line})
    return f"""<!doctype html>
<body style="margin:0;font-family:sans-serif">
<div id="chart" style="height:480px"></div>
<script src="{LWC_URL}" integrity="{LWC_HASH}" crossorigin="anonymous"></script>
<script>
const box = document.getElementById("chart");
if (!window.LightweightCharts) {{
  box.textContent = "The chart library could not be loaded.";
}} else {{
  const data = {values}, L = LightweightCharts;
  const chart = L.createChart(box, {{autoSize: true}});
  chart.addSeries(L.CandlestickSeries, {{upColor: "{UP}", downColor: "{DOWN}", borderVisible: false,
    wickUpColor: "{UP}", wickDownColor: "{DOWN}"}}).setData(data.candles);
  for (const [key, color] of [["fast", "{BLUE}"], ["slow", "{ORANGE}"]]) {{
    chart.addSeries(L.LineSeries, {{color, lineWidth: 2, priceLineVisible: false,
      lastValueVisible: false}}).setData(data[key]);
  }}
  const last = data.candles.length;
  chart.timeScale().setVisibleLogicalRange({{from: last - 250, to: last}});
}}
</script>
</body>"""


def volume_profile(data, bins=24):
    """Volume by price level. Each day's volume is spread evenly between its low and high."""
    bottom, top = float(data["low"].min()), float(data["high"].max())
    step = (top - bottom) / bins or 1.0
    totals = [0.0] * bins
    for low, high, volume in zip(data["low"], data["high"], data["volume"]):
        first = min(int((low - bottom) / step), bins - 1)
        last = min(int((high - bottom) / step), bins - 1)
        if high <= low:
            totals[first] += volume
            continue
        for i in range(first, last + 1):
            overlap = min(high, bottom + (i + 1) * step) - max(low, bottom + i * step)
            totals[i] += volume * max(overlap, 0) / (high - low)
    return pd.DataFrame({"price": [bottom + (i + 0.5) * step for i in range(bins)], "volume": totals})


@st.cache_data(show_spinner="Testing settings...")
def settings_surface(close, fee_rate):
    """Strategy return for each pair of averages (rows: slow, columns: fast).

    Every cell starts on the same date, so the returns can be compared.
    """
    longest = max(SLOW_GRID)
    return pd.DataFrame(
        [[backtest(close.iloc[longest - slow:], fast, slow, fee_rate)[0]["strategy"].iloc[-1] - 1
          for fast in FAST_GRID] for slow in SLOW_GRID],
        index=list(SLOW_GRID), columns=list(FAST_GRID))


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

    chart_tab, backtest_tab, surface_tab, trade_tab = st.tabs(
        ["Chart", "Backtest", "Settings surface", "Paper trade"])

    with chart_tab:
        st.caption(f"Daily candles. Blue: {fast}-day average. Orange: {slow}-day average. "
                   "Drag or scroll to see older days.")
        st.iframe(chart_html(data, fast, slow), height=490)

        st.subheader("Volume profile")
        span = st.radio("Period", ["3 months", "6 months", "1 year", "5 years"], index=2, horizontal=True)
        months = {"3 months": 3, "6 months": 6, "1 year": 12, "5 years": 60}[span]
        recent = data[data.index > data.index[-1] - pd.DateOffset(months=months)]
        if recent["volume"].sum() > 0:
            profile = volume_profile(recent)
            figure = go.Figure(go.Bar(x=profile["volume"], y=profile["price"], orientation="h",
                                      marker_color=BLUE))
            figure.add_hline(y=price, line_dash="dash", line_color=ORANGE, annotation_text="Latest")
            figure.update_layout(xaxis_title="Volume", yaxis_title="Index level", height=450, bargap=0.1,
                                 margin=dict(l=0, r=0, t=10, b=0))
            st.plotly_chart(figure)
            st.caption("Approximate: each day's volume is spread evenly between that day's low and high. "
                       "Index volume is as reported by Yahoo Finance.")
        else:
            st.info("Yahoo Finance reports no volume for this period.")

    with backtest_tab:
        curves, trades = backtest(closed, fast, slow, fee_rate)
        a, b, c = st.columns(3)
        gap = curves["strategy"].iloc[-1] - curves["buy and hold"].iloc[-1]
        a.metric("Strategy return", f"{curves['strategy'].iloc[-1] - 1:+.1%}", f"{gap * 100:+.1f} pts vs buy and hold")
        b.metric("Buy and hold return", f"{curves['buy and hold'].iloc[-1] - 1:+.1%}")
        drawdown = (curves["strategy"] / curves["strategy"].cummax().clip(lower=1) - 1).min()
        c.metric("Strategy worst drop", f"{drawdown:.1%}")
        st.line_chart(curves, color=["#2962FF", "#FF9800"])  # strategy, buy and hold
        st.caption(f"{len(curves)} days, {trades} trades, 100% invested when in the market. "
                   "Past results do not predict future results, and trying many settings "
                   "until one looks good is overfitting.")

    with surface_tab:
        if len(closed) <= max(SLOW_GRID) + 1:
            st.info("Not enough price history for this view.")
        else:
            surface = settings_surface(closed, fee_rate)
            figure = go.Figure(go.Surface(x=surface.columns, y=surface.index, z=surface.values * 100,
                                          colorscale="RdYlGn", cmid=0, colorbar_title="Return %"))
            figure.update_layout(height=550, margin=dict(l=0, r=0, t=0, b=0), scene=dict(
                xaxis_title="Fast (days)", yaxis_title="Slow (days)", zaxis_title="Return %"))
            st.plotly_chart(figure)
            st.caption(f"Strategy return for each pair of averages, all from "
                       f"{closed.index[max(SLOW_GRID)]:%d %b %Y}, so it can differ from the Backtest tab. "
                       "Picking the highest point is overfitting: it may not repeat.")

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
