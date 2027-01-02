# Index Paper Desk

A paper trading and simulation desk for 21 world stock indices, built with Streamlit. It tests strategies with
trading costs included, stress tests them on simulated prices, and enforces risk limits in code.

**Live app:** <https://trading-desk-z2ikvzfrgw8utl46bmjmhb.streamlit.app/>

It is paper only: no API keys, no sign-up and no real orders. An index cannot be bought directly, so the paper
account applies the index's percentage move to USD and ignores exchange rates.

## What's in it

One screen holds a command bar, a watchlist of all 21 indices, the candlestick chart, the order ticket, positions
and risk limits. Typing `nifty` in the command bar switches index, and `buy 500` fills the order ticket. You still
press the button to place the order. The tabs below hold the rest.

| Tab | What it shows |
| --- | --- |
| Indicators | RSI, MACD and volume by price level. The candlestick chart above the tabs uses [Lightweight Charts](https://github.com/tradingview/lightweight-charts) |
| Backtest | Moving average crossover, Bollinger mean reversion, time-series momentum or Supertrend against buy and hold, the return lost to costs, and a risk table (volatility, EWMA volatility, Sharpe, drawdown, VaR, expected shortfall, beta). See [Trading strategies](#trading-strategies) |
| Settings surface | A 3D [Plotly](https://github.com/plotly/plotly.py) view of the backtest return for many pairs of averages |
| Blotter | The selected index's $10,000 paper account and its trades |
| Stress test | 1,000 one-year price paths (Merton jump-diffusion or geometric Brownian motion), with the strategy and risk limits run on each |
| OU pairs | Walk-forward pairs trading on two indices, with a cointegration test, half-life filter and rolling correlation. See [OU pairs](#ou-pairs-trading) |
| Options desk | European calls and puts priced by Black-Scholes-Merton with an assumed skew, Greeks and cash settlement. Buy and sell to close only |

The sidebar sets:

- **Friction:** institutional costs (the default) or a zero-cost ideal. See [Costs and assumptions](#costs-and-assumptions).
- **Strategy:** the index, the two averages, the fee, the short borrow rate and the backtest leverage.
- **Risk limits:** maximum position by delta-equivalent exposure, maximum daily loss, maximum drawdown and a
  kill switch. The gate also checks margin.

## Indices

| Region | Indices |
| --- | --- |
| Americas | S&P 500, Dow Jones, Nasdaq Composite, NYSE Composite, Russell 2000, TSX Composite, Bovespa |
| Europe | FTSE 100, DAX, CAC 40, Euro Stoxx 50, SMI |
| Asia-Pacific | BSE Sensex, Nifty 50, STI (Singapore), Nikkei 225, Hang Seng, Shanghai Composite, KOSPI, ASX 200, TAIEX |

## Trading strategies

The desk tests five strategies. A trend strategy expects a move to continue, and a mean reversion strategy expects
the price to come back towards its average.

| Strategy | Type | Buys when | Exits when | Default settings |
| --- | --- | --- | --- | --- |
| [Moving average crossover](#moving-average-crossover) | Trend | The fast average is above the slow one | The fast average is at or below the slow one | 20 and 100 days |
| [Bollinger mean reversion](#bollinger-mean-reversion) | Mean reversion | The close is below the lower band | The close is at or above the middle band | 20 days, width 2 |
| [Time-series momentum](#time-series-momentum) | Trend | The close is above the close 252 days ago | The close is at or below it | 252 days |
| [Supertrend](#supertrend) | Trend | The close is above the upper band | The close is below the lower band | 10 days, multiplier 3 |
| [OU pairs trading](#ou-pairs-trading) | Mean reversion between two indices | The gap between two indices is unusually wide | The gap returns to its average, or a stop applies | Fixed in code |

No strategy places orders by itself. You place every order with the order ticket and the Options desk yourself. RSI
and MACD on the Chart tab are indicators only, and no strategy uses them.

### Rules shared by the first four

The first four strategies trade one index and are on the Backtest tab.

- They either hold the index or hold cash. They never sell short.
- Each decision uses completed daily closes. The backtest fills at that close, with costs, and the position earns
  from the next day. A decision therefore never uses a later price.
- Cash earns nothing.
- Backtest leverage (1x to 5x) applies while the strategy holds the index, and it is rebalanced daily. You pay
  interest on the borrowed part under institutional friction. Buy and hold is always 1x.
- The backtest starts once the slow moving average has enough history. Momentum starts later if its lookback is
  longer than that.

### Moving average crossover

The strategy compares the average close over a short period with the average close over a long period. It holds
the index on every day that the fast average is above the slow one, and holds cash otherwise.

You set the fast average (5 to 50 days) and the slow average (60 to 200 days) in the sidebar. The header signal,
settings surface and stress test all use this strategy. It reacts late to turns, and it can trade often at a loss
when the price moves sideways.

### Bollinger mean reversion

The middle band is the average close over the window. The lower band is a chosen number of standard deviations
below it. The strategy buys when a close falls below the lower band, and it keeps holding until a close is at or
above the middle band. It does not use the upper band.

The window can be 10 to 50 days and the width 1 to 3 standard deviations. There is no stop, so a long fall can
keep the strategy in a losing position.

### Time-series momentum

The strategy holds the index while today's close is higher than the close a set number of days earlier, and holds
cash otherwise. It checks the condition every day.

The lookback can be 21 to 252 trading days, in steps of 21. A long lookback is slow to react to a sharp turn, and a
short one usually trades more often.

### Supertrend

Supertrend draws two bands around the middle of each day's range, `(high + low) / 2`. The distance to each band is
a multiplier times the average true range (ATR), which measures how far the price typically moves in a day,
including gaps from the previous close.

- The upper band can only move down, and the lower band can only move up. A band resets after a close passes
  through it.
- A close above the upper band starts an upward trend, and the strategy buys.
- A close below the lower band starts a downward trend, and the strategy moves to cash.
- Between the bands, the previous position is kept. The strategy starts in cash.

For example, with made-up figures, a middle price of 5,000, an ATR of 50 and a multiplier of 3 give bands at 4,850
and 5,150. The ATR window can be 7 to 30 days and the multiplier 1 to 5. A larger multiplier gives wider bands and
usually fewer trades.

### OU pairs trading

Pairs trading bets that the gap between two indices will close after it widens. Index A is the one chosen in the
sidebar, and you choose index B on the OU pairs tab. OU stands for Ornstein-Uhlenbeck, a model of a value that is
pulled back towards its average.

The gap, called the spread, is `log(A) - beta x log(B)`, where beta is the hedge ratio fitted from past prices.
The z-score says how many standard deviations the spread is from its average. The model is fitted on the previous
252 days on which both indices traded, and refitted every 21.

A new trade opens only if all of these are true:

- The cointegration test (a test that the two indices keep a stable long-run relationship) gives p below 0.05.
- The half-life, which is the time the spread takes to close half of a gap, is 30 days or less.
- The z-score is at least 2 and at most 3.5, in either direction.

If the z-score is positive, the strategy sells A short and buys B. If it is negative, it buys A and sells B short.
The two legs add up to 100% of equity and are sized by beta. For example, a beta of 0.8 puts about 56% in A and
44% in B. A negative beta, which is unusual, puts both legs on the same side.

An open trade keeps the beta, average and standard deviation it started with. It closes when any of these happens:

- The z-score returns to zero or crosses it.
- The z-score moves beyond 3.5 in either direction. This is the stop, and no new trade opens until the z-score
  is back between -2 and 2.
- A refit gives a cointegration p above 0.05.

Fills happen at the same close when both exchanges close at the same time. Otherwise they happen at the next day's
open, or at the next close where Yahoo's open only repeats the previous close or is zero. The fee, slippage and short borrow
rate apply. The leverage slider does not, and these settings cannot be changed on screen.

## Run it

```bash
pip install -r requirements.txt
streamlit run app.py
```

Daily prices come from Yahoo Finance. Trades last for the browser session. To keep them on your own computer between runs:

```bash
DESK_SAVE=1 streamlit run app.py
```

Run the tests with `python -m unittest`. GitHub Actions runs them on every push and pull request.

The app checks prices and the trade journal and lists what looks wrong. It does not change or drop any data.

## Put it online

1. Fork this repo, or use your own copy.
2. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub.
3. Create an app from the repo, branch `main`, file `app.py`.

Leave `DESK_SAVE` unset on a hosted copy, so each visitor gets a separate paper account.

## How it works

| File | What it does |
| --- | --- |
| `app.py` | The screen and the trade journal file |
| `command.py` | The command bar |
| `data/loader.py` | Index list, per-index assumptions and prices |
| `data/checks.py` | Price and trade journal checks |
| `execution/friction.py` | Every trading cost |
| `execution/ledger.py` | Paper accounts, fills, option settlement and the drawdown replay |
| `risk/gate.py` | The risk gate |
| `strategies/engine.py` | The backtest shared by the single-index strategies |
| `strategies/ma_crossover.py` | Moving average signal, backtest and settings surface |
| `strategies/bollinger.py` | Bollinger band signal and backtest |
| `strategies/momentum.py` | Time-series momentum signal and backtest |
| `strategies/supertrend.py` | Supertrend signal and backtest |
| `strategies/ou_pairs.py` | Pairs calibration, signals and returns |
| `quant/stochastic.py` | Monte Carlo calibration, paths and replay |
| `quant/options_bs.py` | Option prices and Greeks |
| `quant/measures.py` | Risk and return figures |
| `quant/indicators.py` | RSI, MACD and average true range |
| `test_app.py`, `test_quant.py`, `test_checks.py` | Tests |

Each index has its own $10,000 paper account. With `DESK_SAVE=1`, trades go to
`paper_trades.csv` and the kill switch is a file named `STOP`. Delete the CSV to start over. A journal from
an older version is rewritten with the new columns at the next trade.

A drawdown breach in any account locks new entries in all of them. The lock is recalculated from the trade
history, so it lasts until the trades are cleared (reload the page, or delete the CSV) or the Max drawdown
setting is raised above the breach.

## Ideas borrowed from other projects

No code from these projects is copied, and only statsmodels is a dependency.

| Project | Licence | What this repo takes from it |
| --- | --- | --- |
| [GS Quant](https://github.com/goldmansachs/gs-quant) | Apache-2.0 | The kind of risk figures in `quant/measures.py`, and the choice of Bollinger bands, RSI, MACD, exponential volatility and correlation, written from their standard definitions |
| [Lean](https://github.com/QuantConnect/Lean) | Apache-2.0 | The idea of trading on the sign of the past return (`HistoricalReturnsAlphaModel`). The 252-day default lookback is this desk's choice |
| [freqtrade-strategies](https://github.com/freqtrade/freqtrade-strategies) | GPL-3.0 | The idea of adding Supertrend, written here from its standard definition as a single indicator |
| [statsmodels](https://github.com/statsmodels/statsmodels) | BSD-3-Clause | The cointegration test used by OU pairs |
| [Tablasco](https://github.com/goldmansachs/tablasco) | Apache-2.0 | Comparing a result table with a hand-checked one, cell by cell (`test_checks.py`) |
| Legend ([Studio](https://github.com/finos/legend-studio), [Pure](https://github.com/finos/legend-pure), [Engine](https://github.com/finos/legend-engine), [SDLC](https://github.com/finos/legend-sdlc)) | Apache-2.0 | Stated rules that records must meet (`data/checks.py`). The platform itself is not used |
| [Reladomo](https://github.com/goldmansachs/reladomo) | Apache-2.0 | Not used. It keeps both when something was true and when it was recorded; the journal keeps one time |
| [jDMN](https://github.com/goldmansachs/jdmn) | Apache-2.0 | Not used. `risk/gate.py` holds the few rules needed |
| [Eclipse Collections](https://github.com/eclipse-collections/eclipse-collections) | EPL-1.0 and EDL-1.0 | Not used (Java collections) |
| [Obevo](https://github.com/goldmansachs/obevo) | Apache-2.0 | Not used. There is no database |

GS Quant's `gs_quant/timeseries` mixes local calculations with Goldman Sachs data access. For example,
`econometrics.py` imports `GsDataApi`, and its `sharpe_ratio` is registered as needing a session, while
`volatility`, `beta` and `max_drawdown` are not. This was read from the source, not run.

## Costs and assumptions

| Cost | Institutional setting |
| --- | --- |
| Fee | The sidebar value, 0.05% by default |
| Slippage | Base spread of 1 to 5 bps, plus 500 x (high - low) / close bps |
| Borrowed money | The index's short rate plus 1% a year |
| Short legs | 0.5% to 1.5% a year |
| Options | An extra 2% of the premium each way |

Margin is 8% to open and 6% to keep for every index. Currencies are ignored: a proxy contract is worth its
multiplier in US dollars per index point, and fractions of a contract are allowed.

The per-index figures in `data/loader.py` are approximate, as of December 2026. Only these were looked up:
the US, UK, euro area, Japan, Canada, India and China rates (some from a single secondary source); the
S&P 500, FTSE 100, Nikkei 225 and ASX 200 yields; and the micro futures multipliers for the S&P 500, Dow
and Russell 2000. The DAX multiplier of 1 per point comes from the design spec. **Everything else is an
assumption**, including the other rates and yields, the Euro Stoxx 50 multiplier, all margins, spreads and
the option skew. Check them before relying on a number.

## Limits

- Yahoo Finance access is unofficial, so it can be delayed, fail or rate limit.
- For the ASX 200 during the Australian summer, the daily loss limit can miss that day's move for about an hour a day.
- The backtest fills at the daily close with a modelled slippage, so real results may be worse.
- Pairs on exchanges that close at different times fill on the next day. Where Yahoo's open only repeats the
  previous close (for example ASX 200 and FTSE 100), the next close is used.
- Many pairs rarely or never pass the cointegration filter.
- The stress test takes its drift from one year of prices, and its synthetic days have no high or low.
- Option prices come from a model and realised volatility, not from market quotes.
- The drawdown lock is checked at daily closes, not within the day.
- The candlestick chart loads its library from unpkg.com, so it needs that site to be reachable.
- The volume profile is an estimate from daily candles, not from individual trades.
- The header signal, settings surface and stress test use the moving average crossover only.
- The single-index strategies are long or cash only.
- The default settings of time-series momentum and Supertrend were not tuned.
- Bollinger mean reversion has no stop, so it stays in through a long fall until the price reaches the middle band.
- Choosing the best point on the settings surface is overfitting.
- Five years of daily candles is too little to prove a strategy works.
- The price checks use fixed limits (a move over 20%, a gap over 14 days), so a real crash is also listed.
- `DESK_SAVE=1` is for one person on their own computer: everyone using that server shares the journal.

## Disclaimer

For research and education only. This is not financial advice.
