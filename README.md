# Index Paper Desk

A paper trading and simulation desk for 21 world stock indices, built with Streamlit. It tests strategies with
trading costs included, stress tests them on simulated prices, and enforces risk limits in code.

**Live app:** <https://trading-desk-z2ikvzfrgw8utl46bmjmhb.streamlit.app/>

It is paper only: no API keys, no sign-up and no real orders. An index cannot be bought directly, so the paper
account applies the index's percentage move to USD and ignores exchange rates.

## What's in it

| Tab | What it shows |
| --- | --- |
| Chart | Daily candlesticks with two moving averages ([Lightweight Charts](https://github.com/tradingview/lightweight-charts)), RSI, MACD and volume by price level |
| Backtest | Moving average crossover, Bollinger mean reversion, time-series momentum or Supertrend against buy and hold, the return lost to costs, and a risk table (volatility, EWMA volatility, Sharpe, drawdown, VaR, expected shortfall, beta) |
| Settings surface | A 3D [Plotly](https://github.com/plotly/plotly.py) view of the backtest return for many pairs of averages |
| Paper trade | A $10,000 account for each index, behind the risk gate |
| Stress test | 1,000 one-year price paths (Merton jump-diffusion or geometric Brownian motion), with the strategy and risk limits run on each |
| OU pairs | Walk-forward pairs trading on two indices, with a cointegration test, half-life filter and rolling correlation |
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
- Time-series momentum and Supertrend are long or cash only, with default settings that were not tuned.
- Bollinger mean reversion has no stop, so it stays in through a long fall until the price reaches the middle band.
- Choosing the best point on the settings surface is overfitting.
- Five years of daily candles is too little to prove a strategy works.
- The price checks use fixed limits (a move over 20%, a gap over 14 days), so a real crash is also listed.
- `DESK_SAVE=1` is for one person on their own computer: everyone using that server shares the journal.

## Disclaimer

For research and education only. This is not financial advice.
