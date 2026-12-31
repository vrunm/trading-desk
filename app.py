"""Index Paper Desk: a Streamlit app for paper trading world stock indices."""
import csv
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import command
from data.checks import price_problems, trade_problems
from data.loader import (AS_OF, INDICES, INITIAL_MARGIN, MAINTENANCE_MARGIN, METADATA,
                         completed, completed_closes, day_open, fetch_prices,
                         fetch_quotes)
from execution.friction import IDEAL, institutional
from execution.ledger import (FIELDS, account, drawdown_breached, place_option, place_order, settlements,
                              summary)
from quant import stochastic
from quant.indicators import macd, rsi
from quant.measures import measures
from quant.options_bs import atm_vol, price_greeks, skewed_vol
from strategies import bollinger, momentum, ou_pairs, supertrend
from strategies.ma_crossover import SLOW_GRID, backtest, settings_surface, signal

ROOT = Path(__file__).parent
JOURNAL = ROOT / "paper_trades.csv"
STOP_FILE = ROOT / "STOP"  # while this file exists, every order is refused
UP, DOWN, BLUE, ORANGE = "#2FBF8F", "#FF6B6B", "#3D86FF", "#FF9800"
PANEL, GRID, INK = "#0E1318", "#1B242D", "#EAF2FA"  # as in .streamlit/config.toml
LWC_URL = "https://unpkg.com/lightweight-charts@5.4.0/dist/lightweight-charts.standalone.production.js"
LWC_HASH = "sha384-oqMcaI4Wk8y8LxBb5ZeIshGgv++WObZxJFlX2Q4YR6G15wDLNptTLuNelkiGmQzX"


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
<body style="margin:0;font-family:sans-serif;background:{PANEL};color:{INK}">
<div id="chart" style="height:480px"></div>
<script src="{LWC_URL}" integrity="{LWC_HASH}" crossorigin="anonymous"></script>
<script>
const box = document.getElementById("chart");
if (!window.LightweightCharts) {{
  box.textContent = "The chart library could not be loaded.";
}} else {{
  const data = {values}, L = LightweightCharts;
  const chart = L.createChart(box, {{autoSize: true,
    layout: {{background: {{color: "{PANEL}"}}, textColor: "{INK}"}},
    grid: {{vertLines: {{color: "{GRID}"}}, horzLines: {{color: "{GRID}"}}}}}});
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


def indicator_figures(closed, days=250):
    """RSI and MACD charts for the last days completed candles."""
    line, smoothed = macd(closed)
    strength = go.Figure(go.Scatter(x=closed.index[-days:], y=rsi(closed).iloc[-days:],
                                    name="RSI", line_color=BLUE))
    for level in (30, 70):
        strength.add_hline(y=level, line_dash="dot", line_color="gray")
    strength.update_yaxes(range=[0, 100])
    trend = go.Figure([go.Scatter(x=closed.index[-days:], y=values.iloc[-days:], name=label,
                                  line_color=color)
                       for values, label, color in ((line, "MACD", BLUE),
                                                    (smoothed, "Signal", ORANGE))])
    for figure in (strength, trend):
        figure.update_layout(height=220, margin=dict(l=0, r=0, t=10, b=0))
    return strength, trend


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


def load_trades():
    if not JOURNAL.exists():
        return []
    with JOURNAL.open(newline="") as f:
        return list(csv.DictReader(f))


def save_trade(trade):
    """Append one row. A journal from an older version is first rewritten with the new columns."""
    header = None
    if JOURNAL.exists():
        with JOURNAL.open(newline="") as f:
            header = next(csv.reader(f), None)
    if header and header != FIELDS:
        old = load_trades()
        fresh = JOURNAL.with_suffix(".tmp")
        with fresh.open("w", newline="") as f:
            writer = csv.DictWriter(f, FIELDS)
            writer.writeheader()
            writer.writerows(old)
        fresh.replace(JOURNAL)
    with JOURNAL.open("a", newline="") as f:
        writer = csv.DictWriter(f, FIELDS)
        if not header:
            writer.writeheader()
        writer.writerow(trade)


@st.cache_data(show_spinner="Simulating 1,000 paths...")
def stress_test(history, jumps, fast, slow, size, cost, financing, max_daily_loss, max_drawdown):
    fit = stochastic.calibrate(history)
    paths = stochastic.simulate(fit, float(history.iloc[-1]), jumps)
    result = stochastic.replay(history, paths, fast, slow, size, cost, financing,
                               max_daily_loss, max_drawdown)
    bands = np.percentile(paths, [5, 25, 50, 75, 95], axis=1)
    return fit, bands, paths[:, :5], result


# --- Streamlit screen ---

def backtest_view(data, closed, fast, slow, leverage, friction, meta):
    slip = friction.slip(data["high"], data["low"], data["close"], meta.spread_bps).loc[closed.index]
    chosen = st.radio("Backtest strategy", ["Moving average crossover", "Bollinger mean reversion",
                                            "Time-series momentum", "Supertrend"], horizontal=True)
    if chosen.startswith("Bollinger"):
        a, b = st.columns(2)
        window = a.slider("Band window (days)", 10, 50, 20)
        width = b.slider("Band width (standard deviations)", 1.0, 3.0, 2.0, 0.25)

        def test(*costs):
            return bollinger.backtest(closed, window, width, slow, *costs)

        st.caption("Buys on a close below the lower band and sells on a close at or above the middle "
                   "band. It starts on the same day as the crossover, so the two can be compared.")
    elif chosen == "Time-series momentum":
        lookback = st.slider("Lookback (days)", 21, 252, 252, 21)
        start = max(slow, lookback + 1)
        if len(closed) <= start + 1:
            st.info("Not enough price history for this lookback.")
            return

        def test(*costs):
            return momentum.backtest(closed, lookback, start, *costs)

        st.caption("Holds while the close is above the close this many days earlier. A lookback "
                   "longer than the slow average starts later than the crossover.")
    elif chosen == "Supertrend":
        a, b = st.columns(2)
        window = a.slider("ATR window (days)", 7, 30, 10)
        multiplier = b.slider("ATR multiplier", 1.0, 5.0, 3.0, 0.5)

        def test(*costs):
            return supertrend.backtest(data.loc[closed.index], window, multiplier, slow, *costs)

        st.caption("Holds after a close above the upper band, until a close below the lower band. It "
                   "starts on the same day as the crossover, so the two can be compared.")
    else:
        def test(*costs):
            return backtest(closed, fast, slow, *costs)

    curves, trades = test(friction.fee_rate, slip, leverage, friction.financing_rate(meta.rate))
    ideal, _ = test(0.0, None, leverage)
    total = curves["strategy"].iloc[-1] - 1
    a, b, c, d = st.columns(4)
    gap = curves["strategy"].iloc[-1] - curves["buy and hold"].iloc[-1]
    a.metric("Strategy return", f"{total:+.1%}", f"{gap * 100:+.1f} pts vs buy and hold")
    b.metric("Buy and hold return", f"{curves['buy and hold'].iloc[-1] - 1:+.1%}")
    risk = {column: measures(curves[column], curves["buy and hold"], meta.rate) for column in curves}
    c.metric("Strategy worst drop", f"{risk['strategy']['max drawdown']:.1%}")
    d.metric("Lost to friction", f"{(ideal['strategy'].iloc[-1] - 1 - total) * 100:.1f} pts")
    st.line_chart(curves, color=[BLUE, ORANGE])  # strategy, buy and hold
    st.caption(f"{len(curves)} days, {trades} trades, {leverage:g}x when in the market (rebalanced "
               "daily). Buy and hold is 1x. Past results do not predict future results, and trying "
               "many settings until one looks good is overfitting.")
    st.subheader("Risk")
    st.dataframe(pd.DataFrame({column: {key: show(key, value) for key, value in figures.items()}
                               for column, figures in risk.items()}))
    st.caption(f"VaR and expected shortfall are historical daily losses. Sharpe is over a "
               f"{meta.rate:.2%} cash rate, but the backtest pays nothing on cash, so days out of the "
               "market count against the strategy. Beta is against buy and hold. EWMA volatility "
               "gives recent days more weight.")


def show(key, value):
    """One risk figure as text."""
    if math.isnan(value):
        return "n/a"
    return f"{value:.2f}" if key in ("Sharpe", "beta") else f"{value:.1%}"


def problem_view(title, problems):
    if problems:
        with st.expander(f"{title}: {len(problems)} found"):
            st.text("\n".join(problems[:50]))


def surface_view(data, closed, leverage, friction, meta):
    if len(closed) <= max(SLOW_GRID) + 1:
        st.info("Not enough price history for this view.")
        return
    slip = friction.slip(data["high"], data["low"], data["close"], meta.spread_bps).loc[closed.index]
    surface = settings_surface(closed, friction.fee_rate, slip, leverage,
                               friction.financing_rate(meta.rate))
    figure = go.Figure(go.Surface(x=surface.columns, y=surface.index, z=surface.values * 100,
                                  colorscale="RdYlGn", cmid=0, colorbar_title="Return %"))
    figure.update_layout(height=550, margin=dict(l=0, r=0, t=0, b=0), scene=dict(
        xaxis_title="Fast (days)", yaxis_title="Slow (days)", zaxis_title="Return %"))
    st.plotly_chart(figure)
    st.caption(f"Crossover strategy return for each pair of averages, all from "
               f"{closed.index[max(SLOW_GRID)]:%d %b %Y}, so it can differ from the Backtest tab. "
               "Picking the highest point is overfitting: it may not repeat.")


def stress_view(data, closed, fast, slow, friction, meta, max_position, max_daily_loss,
                max_drawdown):
    if len(closed) <= stochastic.TRADING_DAYS:
        st.info("Not enough price history for this view.")
        return
    model = st.radio("Price model", ["Jump-diffusion (Merton)", "Geometric Brownian motion"],
                     horizontal=True)
    year = data.loc[closed.index].tail(stochastic.TRADING_DAYS)
    slip = float(friction.slip(year["high"], year["low"], year["close"], meta.spread_bps).median())
    fit, bands, samples, result = stress_test(
        closed, model.startswith("Jump"), fast, slow, max_position, friction.fee_rate + slip,
        friction.financing_rate(meta.rate), max_daily_loss, max_drawdown)

    a, b, c, d = st.columns(4)
    a.metric("Kill-switch breach", f"{result['breach_share']:.1%}")
    b.metric("Paths with a daily-loss hit", f"{result['loss_hit_share']:.1%}",
             f"{result['loss_days']:.1f} days per path", delta_color="off", delta_arrow="off")
    c.metric("95th percentile worst drop", f"{result['drawdown_95']:.1%}")
    d.metric("Median 1-year result", f"{np.median(result['equity']) - 1:+.1%}")

    days = list(range(1, bands.shape[1] + 1))
    figure = go.Figure()
    for low, high, shade, label in ((0, 4, 0.12, "5-95%"), (1, 3, 0.25, "25-75%")):
        figure.add_scatter(x=days, y=bands[low], line_width=0, showlegend=False, hoverinfo="skip")
        figure.add_scatter(x=days, y=bands[high], line_width=0, fill="tonexty", name=label,
                           fillcolor=f"rgba(61,134,255,{shade})")
    for i in range(samples.shape[1]):
        figure.add_scatter(x=days, y=samples[:, i], line=dict(width=1), opacity=0.6,
                           showlegend=False)
    figure.add_scatter(x=days, y=bands[2], line=dict(color=ORANGE, width=3), name="Median")
    figure.update_layout(height=450, xaxis_title="Trading days ahead", yaxis_title="Index level",
                         margin=dict(l=0, r=0, t=10, b=0))
    st.plotly_chart(figure)

    jumps = (f", {fit['lambda']:.1f} jumps a year of mean {fit['jump_mean']:+.1%}"
             if model.startswith("Jump") else "")
    vol = fit["sigma"] if model.startswith("Jump") else fit["gbm_sigma"]
    st.caption(f"Tests the moving average crossover. Fitted on the last 252 days: drift {fit['mu']:+.1%}, volatility {vol:.1%}{jumps}. "
               f"Position size is the max position setting ({max_position:.0%} of equity). Slippage "
               "uses last year's median daily range. After a drawdown breach no new position is "
               "opened. The drift comes from one year of prices and strongly affects the result.")


def pairs_view(data, name, friction, meta):
    others = [other for other in METADATA if other != name]
    second = st.selectbox("Second index", others,
                          index=others.index("Dow Jones") if "Dow Jones" in others else 0)
    other = METADATA[second]
    try:
        prices, run = ou_pairs.run_pair(completed(data), completed(fetch_prices(other.symbol)))
    except Exception as error:  # a failed fetch must not blank the other tabs
        st.error(f"Could not test this pair: {error}")
        return
    wait = ou_pairs.delayed(meta.close_utc, other.close_utc)
    spreads = (meta.spread_bps, other.spread_bps)
    net = ou_pairs.returns(prices, run, friction, spreads, wait)
    gross = ou_pairs.returns(prices, run, IDEAL, spreads, wait)
    curves = pd.DataFrame({"net": (1 + net["net"]).cumprod(),
                           "before costs": (1 + gross["net"]).cumprod()})
    held = run["position"]
    entries = int(((held != 0) & (held != held.shift(fill_value=0))).sum())
    latest = run.iloc[-1]

    a, b, c, d = st.columns(4)
    a.metric("Net return", f"{curves['net'].iloc[-1] - 1:+.1%}")
    b.metric("Costs paid", f"{net['cost'].sum():.1%}", f"{entries} entries", delta_color="off", delta_arrow="off")
    half = latest["half_life"]
    c.metric("Half-life now", f"{half:.1f} days" if math.isfinite(half) else "no reversion")
    d.metric("Cointegration p now", f"{latest['p_value']:.3f}")
    if not entries:
        st.info("This pair never passed the filters, so it was never traded.")
    if wait:
        stale = [n for n, leg in ((name, "a"), (second, "b")) if ou_pairs.stale_open(prices[leg])]
        st.caption("These exchanges close at different times, so fills wait for the next day's open."
                   + (f" {' and '.join(stale)}: Yahoo's open repeats the previous close, so the next "
                      "close is used." if stale else ""))

    figure = go.Figure()
    figure.add_scatter(x=run.index, y=run["z"], name="Z-score", line_color=BLUE)
    figure.add_scatter(x=run.index, y=run["position"], name="Position", line_color=ORANGE,
                       line_shape="hv")
    for level, color in ((2, DOWN), (-2, UP), (3.5, "gray"), (-3.5, "gray")):
        figure.add_hline(y=level, line_dash="dot", line_color=color)
    figure.update_layout(height=350, margin=dict(l=0, r=0, t=10, b=0))
    st.plotly_chart(figure)
    st.line_chart(curves, color=[BLUE, ORANGE])  # net, before costs
    st.subheader("Rolling correlation (60 days)")
    st.line_chart(ou_pairs.rolling_correlation(prices).loc[run.index].rename("correlation"), color=BLUE)
    st.caption("Correlation of daily returns on shared days."
               + (" These exchanges close at different times, which usually lowers same-day "
                  "correlation." if wait else ""))
    st.caption(f"Out of sample from {run.index[0]:%d %b %Y}. Fitted on the previous 252 shared days, "
               "refitted every 21. Entry at z of 2, exit at 0, stop at 3.5 or when cointegration "
               "fails. Positions total 100% of equity across both legs; currencies are ignored. "
               "Testing many pairs until one works is overfitting.")


def account_view(state):
    a, b, c, d = st.columns(4)
    a.metric("Equity", f"${state['equity']:,.2f}")
    b.metric("Cash", f"${state['cash']:,.2f}")
    c.metric("Holding", f"{state['units']:.6f} units")
    d.metric("Exposure (delta)", f"${state['exposure']:,.2f}",
             f"margin ${state['exposure'] * INITIAL_MARGIN:,.0f}", delta_color="off", delta_arrow="off")


def options_view(state, price, atm, meta, max_position, fee_rate, spread, submit):
    days = st.selectbox("Expiry", [7, 14, 30, 60, 90], index=2, format_func=lambda d: f"{d} days")
    today = datetime.now(timezone.utc).date()
    expiry = (today + timedelta(days=days)).isoformat()
    moneyness = [0.9 + 0.025 * i for i in range(9)]

    def strike_for(level):
        return float(round(price * level))

    rows = []
    for level in moneyness:
        strike = strike_for(level)
        vol = float(skewed_vol(atm, strike, price))
        row = {"strike": strike, "vol %": vol * 100}
        for kind in ("call", "put"):
            greeks = price_greeks(price, strike, days / 365, meta.rate, meta.dividend, vol, kind)
            row |= {f"{kind} {key}": value for key, value in greeks.items()}
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True,
                 column_config={key: st.column_config.NumberColumn(format="%.4g") for key in rows[0]})
    size_note = "copies a listed micro future" if meta.listed else "an assumption"
    st.caption(f"Model prices in index points, not market quotes. At-the-money volatility is the "
               f"30-day realised {atm:.1%}, with an assumed skew. Rate {meta.rate:.2%}, dividend "
               f"yield {meta.dividend:.1%} (approximate or assumed, see README; {AS_OF}). One contract is "
               f"${meta.multiplier:g} a point ({size_note}); fractions are allowed. Delta and gamma "
               "are per point, theta per day, vega per 1 volatility point.")

    with st.form("buy option"):
        a, b, c = st.columns(3)
        kind = a.radio("Type", ["call", "put"], horizontal=True)
        level = b.selectbox("Strike", moneyness, index=4,
                            format_func=lambda m: f"{strike_for(m):,.0f} ({m:.1%})")
        contracts = c.number_input("Contracts", 0.0, value=0.01, step=0.01, format="%.4f")
        if st.form_submit_button("Buy option"):
            submit("buy", kind, strike_for(level), expiry, contracts)

    room = max(max_position * state["equity"] - state["exposure"], 0)
    at_money = price_greeks(price, strike_for(1.0), days / 365, meta.rate, meta.dividend, atm, "call")
    per_contract = abs(at_money["delta"]) * price * meta.multiplier
    premium = at_money["price"] * (1 + spread) * (1 + fee_rate) * meta.multiplier
    largest = min(room / per_contract, max(state["cash"], 0) / premium)
    st.caption(f"The risk gate allows about {largest:.4f} at-the-money calls at this expiry.")

    st.subheader("Open options")
    if not state["options"]:
        st.caption("None.")
        return
    table = pd.DataFrame(state["options"])
    for key in ("price", "delta", "gamma", "theta", "vega"):
        table[f"position {key}"] = table["units"] * table[key]
    st.dataframe(table[["kind", "strike", "expiry", "units", "price", "position price",
                        "position delta", "position gamma", "position theta", "position vega"]]
                 .rename(columns={"position price": "value $"}), hide_index=True)
    a, b, c, d = st.columns(4)
    a.metric("Delta ($ per point)", f"{table['position delta'].sum():,.3f}")
    b.metric("Gamma", f"{table['position gamma'].sum():,.5f}")
    c.metric("Theta ($ per day)", f"{table['position theta'].sum():,.2f}")
    d.metric("Vega ($ per vol point)", f"{table['position vega'].sum():,.2f}")
    with st.form("close option"):
        labels = {(o["kind"], o["strike"], o["expiry"]): o["units"] for o in state["options"]}
        key = st.selectbox("Position", list(labels),
                           format_func=lambda k: f"{k[0]} {k[1]:,.0f}, expires {k[2]}")
        if st.form_submit_button("Sell to close"):
            submit("sell", *key, labels[key] / meta.multiplier)
    st.caption("Buying and selling to close only: no option writing. An option settles for cash at "
               "the close on its expiry date, once a later day's prices are in.")


def watchlist_view(current):
    st.markdown("**Watchlist**")
    try:
        quotes = fetch_quotes(tuple(INDICES.values()))
    except Exception as error:  # the desk still works without the list
        st.caption(f"Quotes unavailable: {error}")
        return
    rows = [{"Index": ("▸ " if name == current else "") + name.split(" (")[0],
             "Last": quotes.get(symbol, (None, None))[0], "Chg %": quotes.get(symbol, (None, None))[1]}
            for name, symbol in INDICES.items()]
    table = pd.DataFrame(rows).style.format({"Last": "{:,.0f}", "Chg %": "{:+.2f}"}, na_rep="n/a").map(
        lambda v: f"color: {UP if v > 0 else DOWN}" if pd.notna(v) and round(v, 2) else "", subset=["Chg %"])
    st.dataframe(table, hide_index=True, height=690)


def positions_view(accounts, current, state, max_position, max_daily_loss, stop, locked):
    st.markdown("**Positions**")
    names = {symbol: name.split(" (")[0] for name, symbol in INDICES.items()}
    held = [{"Index": names[pair], "Units": round(units, 6)}
            for pair, units in ((pair, account([t for t in accounts if t["pair"] == pair])[1])
                                for pair in sorted({t["pair"] for t in accounts})) if abs(units) > 1e-9]
    if held:
        st.dataframe(pd.DataFrame(held), hide_index=True)
    else:
        st.caption("No index units held.")
    st.markdown(f"**Risk limits, {current.split(' (')[0]}**")
    used = state["exposure"] / state["equity"] if state["equity"] > 0 else 0.0
    st.progress(min(used / max_position, 1.0), f"Exposure {used:.1%} of {max_position:.0%}")
    st.caption(f"Daily loss limit {max_daily_loss:.0%}. Kill switch {'ON' if stop else 'off'}. "
               f"Drawdown lock {'ON' if locked else 'off'}.")


def run_command():
    """Act on the command bar, before the widgets it changes are drawn."""
    text = st.session_state.command
    if not text.strip():
        return
    try:
        name, side, value = command.parse(text, INDICES)
    except ValueError as error:
        st.session_state.command_error = str(error)
        return
    if name:
        st.session_state.index = name
    if side:
        st.session_state.side, st.session_state.value = side, value
        st.session_state.sell_all = False  # a typed value must not be replaced by the whole holding
    st.session_state.command = ""


def main():
    st.set_page_config(page_title="Index Paper Desk", layout="wide")
    st.markdown("<style>[data-testid='stMainBlockContainer']{padding-top:2.5rem}</style>",
                unsafe_allow_html=True)
    st.markdown("### Index Paper Desk :blue-badge[PAPER]")
    st.caption("Paper trading only: no real money, no API keys. Research and education, not financial advice.")
    st.text_input("Command", key="command", on_change=run_command,
                  placeholder="nifty  |  buy 500  |  dax sell 200   (fills the ticket, you confirm)")
    if "command_error" in st.session_state:
        st.warning(st.session_state.pop("command_error"))
    if "filled" in st.session_state:
        st.success(st.session_state.pop("filled"))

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
        name = st.selectbox("Index", list(INDICES), key="index")
        mode = st.radio("Friction", ["Institutional", "Zero-friction ideal"],
                        help="Ideal charges no fee, slippage, financing, borrow or option spread.")
        st.subheader("Strategy")
        fast = st.slider("Fast average (days)", 5, 50, 20)
        slow = st.slider("Slow average (days)", 60, 200, 100)
        fee_input = st.number_input("Fee per trade (%)", 0.0, 2.0, 0.05, 0.05) / 100
        borrow = st.slider("Short borrow rate (% a year)", 0.5, 1.5, 1.0, 0.1) / 100
        leverage = st.slider("Backtest leverage", 1.0, 5.0, 1.0, 0.5)
        st.subheader("Risk limits")
        max_position = st.slider("Max position (% of equity)", 5, 500, 25,
                                 help="Delta-equivalent. Above 100% the account borrows.") / 100
        max_daily_loss = st.slider("Max daily loss (%)", 1, 20, 3) / 100
        max_drawdown = st.slider("Max drawdown (%)", 5, 50, 15) / 100
        if SAVE:
            st.session_state.stop = STOP_FILE.exists()
        stop = st.toggle("Kill switch", key="stop", on_change=set_stop)

    meta = METADATA[name]
    symbol = meta.symbol
    friction = institutional(fee_input, borrow) if mode == "Institutional" else IDEAL

    try:
        data = fetch_prices(symbol)
    except Exception as error:  # Yahoo is unofficial and can fail or rate limit
        st.error(f"Could not load prices from Yahoo Finance: {error}")
        st.stop()

    problem_view("Price data checks", price_problems(data))
    price = float(data["close"].iloc[-1])
    closed = completed_closes(data)
    if len(closed) <= slow + 1:
        st.error("Not enough price history for these averages.")
        st.stop()
    long_now = bool(signal(closed, fast, slow).iloc[-1])
    atm = atm_vol(closed)
    last = data.loc[closed.index[-1]]  # today's range is still forming
    slip = float(friction.slip(last["high"], last["low"], last["close"], meta.spread_bps))
    financing = friction.financing_rate(meta.rate)

    watch, centre, desk = st.columns([1.1, 2.4, 1.3])
    with watch:
        watchlist_view(name)
    left, right = centre.columns(2)
    left.metric(f"{name} level (points)", f"{price:,.2f}")
    right.caption("Moving average signal (last completed day)")
    right.subheader(":green[Hold index]" if long_now else ":red[Hold cash]")

    with centre:
        st.caption(f"Price date: {data.index[-1]:%d %b %Y}. Yahoo Finance, may be delayed. Paper orders fill at "
                   "this level, even when the market is closed.")
        st.caption(f"Daily candles. Blue: {fast}-day average. Orange: {slow}-day average. "
                   "Drag or scroll to see older days.")
        st.iframe(chart_html(data, fast, slow), height=490)
        st.caption("An index cannot be bought directly; real trades use a fund or future. "
                   "This paper account applies the index's percentage moves to USD and ignores exchange rates.")

    everything = load_trades() if SAVE else st.session_state.trades
    problem_view("Trade journal checks", trade_problems(everything))

    def record(trade):
        if SAVE:
            save_trade(trade)
            trade = {key: str(value) for key, value in trade.items()}  # as read back from the file
        everything.append(trade)

    # Settle expired options, then replay every account for the drawdown lock.
    locked = False
    for pair in sorted({t["pair"] for t in everything}):
        try:
            other = data if pair == symbol else fetch_prices(pair)
        except Exception as error:
            st.warning(f"Cannot price the {pair} account ({error}), so new entries are locked.")
            locked = True
            continue
        for row in settlements([t for t in everything if t["pair"] == pair], completed_closes(other)):
            record(row)
        trades = [t for t in everything if t["pair"] == pair]
        if drawdown_breached(trades, completed_closes(other), float(other["close"].iloc[-1]),
                             max_drawdown):
            locked = True
            st.error(f"Maximum drawdown was breached in the {pair} account. "
                     "New entries are locked in every account.")

    history = [t for t in everything if t["pair"] == symbol]
    state = summary(history, meta, price, atm)
    if state["exposure"] * MAINTENANCE_MARGIN > state["equity"]:
        st.error("Margin call: equity is below maintenance margin. Reduce the position.")

    def finish(reason, trade, message):
        if reason:
            st.error(f"Refused: {reason}")
        else:
            record(trade)
            st.session_state.filled = message
            st.rerun()

    def submit_option(side, kind, strike, expiry, contracts):
        reason, trade = place_option(
            everything, symbol, side, kind, strike, expiry, contracts, price, day_open(data), atm,
            max_position, max_daily_loss, friction.fee_rate, stop,
            half_spread=friction.option_spread, financing=financing, locked=locked)
        finish(reason, trade, f"Paper {side} of {contracts:.4f} {kind} at {strike:,.0f} recorded.")

    with desk:
        st.markdown("**Order ticket**")
        st.session_state.setdefault("side", "buy")
        st.session_state.setdefault("value", 500.0)
        with st.form("order"):
            side = st.radio("Side", ["buy", "sell"], horizontal=True, key="side")
            value = st.number_input("Order value (USD)", 0.0, step=100.0, key="value")
            sell_all = st.checkbox("Sell everything I hold (sell only)", key="sell_all")
            if st.form_submit_button("Place paper order", type="primary"):
                if side == "sell" and sell_all:
                    value = state["units"] * price
                reason, trade = place_order(
                    everything, symbol, side, value, price, day_open(data), max_position,
                    max_daily_loss, friction.fee_rate, stop, slip=slip, financing=financing,
                    atm=atm, locked=locked)
                finish(reason, trade, f"Paper {side} of ${value:,.2f} {name} recorded.")
        st.caption(f"Slippage on a fill now: {slip * 10_000:.1f} bps. Borrowed cash costs "
                   f"{financing:.2%} a year. Margin: {INITIAL_MARGIN:.0%} to open, "
                   f"{MAINTENANCE_MARGIN:.0%} to keep (assumed).")
        positions_view(everything, name, state, max_position, max_daily_loss, stop, locked)

    chart_tab, backtest_tab, surface_tab, trade_tab, stress_tab, pairs_tab, options_tab = st.tabs(
        ["Indicators", "Backtest", "Settings surface", "Blotter", "Stress test", "OU pairs",
         "Options desk"])

    with chart_tab:
        strength, trend = indicator_figures(closed)
        st.subheader("RSI (14 days)")
        st.plotly_chart(strength)
        st.subheader("MACD (12, 26, 9)")
        st.plotly_chart(trend)
        st.caption("Completed days only, the last 250. These charts scroll separately from the candles above.")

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
        backtest_view(data, closed, fast, slow, leverage, friction, meta)

    with surface_tab:
        surface_view(data, closed, leverage, friction, meta)

    with trade_tab:
        account_view(state)
        if not SAVE:
            st.caption("Trades last until you close or reload this page.")
        history = [t for t in everything if t["pair"] == symbol]
        if history:
            st.dataframe(pd.DataFrame(history).rename(columns={"pair": "symbol"}), hide_index=True)

    with stress_tab:
        stress_view(data, closed, fast, slow, friction, meta, max_position, max_daily_loss,
                    max_drawdown)

    with pairs_tab:
        pairs_view(data, name, friction, meta)

    with options_tab:
        account_view(state)
        options_view(state, price, atm, meta, max_position, friction.fee_rate,
                     friction.option_spread, submit_option)


if __name__ == "__main__":
    main()
