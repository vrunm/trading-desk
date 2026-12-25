# Index Paper Desk

A small paper trading desk for major world stock indices: a backtest with fees, and risk limits enforced
in code. It uses light trading-platform colours, set in `.streamlit/config.toml`.

**Live app:** <https://trading-desk-z2ikvzfrgw8utl46bmjmhb.streamlit.app/>

- **Markets:** 21 indices, daily candles from Yahoo Finance.
- **Strategy:** moving average crossover, compared with buy and hold.
- **Chart:** daily candlesticks with both moving averages, drawn with
  [Lightweight Charts](https://github.com/tradingview/lightweight-charts).
- **Volume profile:** traded volume by price level, over 3 months to 5 years.
- **Settings surface:** a 3D [Plotly](https://github.com/plotly/plotly.py) view of the backtest return for
  many pairs of averages.
- **Risk gate:** maximum position size, daily loss limit and a kill switch.
- **Paper only:** no API keys, no accounts, no real orders.

An index cannot be bought directly. The paper account applies the index's percentage move to USD and
ignores exchange rates.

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

Trades last for the browser session. To keep them on your own computer between runs:

```bash
DESK_SAVE=1 streamlit run app.py
```

Run the tests with `python -m unittest`.

## Put it online

1. Fork this repo, or use your own copy.
2. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub.
3. Create an app from the repo, branch `main`, file `app.py`.

Leave `DESK_SAVE` unset on a hosted copy, so each visitor gets a separate paper account.

## How it works

| File | What it does |
| --- | --- |
| `app.py` | The whole app: prices, strategy, backtest, charts, risk gate, trade journal and screen |
| `requirements.txt` | Python packages |
| `test_app.py` | Tests |

Each index has its own $10,000 paper account. With `DESK_SAVE=1`, trades go to
`paper_trades.csv` and the kill switch is a file named `STOP`. Delete the CSV to start over.

## Limits

- Yahoo Finance access is unofficial, so it can be delayed, fail or rate limit.
- For the ASX 200 during the Australian summer, the daily loss limit can miss that day's move for about an hour a day.
- The backtest fills at the daily close and ignores slippage, so real results would be worse.
- The candlestick chart loads its library from unpkg.com, so it needs that site to be reachable.
- The volume profile is an estimate from daily candles, not from individual trades.
- Choosing the best point on the settings surface is overfitting.
- Five years of daily candles is too little to prove a strategy works.
- `DESK_SAVE=1` is for one person on their own computer: everyone using that server shares the journal.

## Disclaimer

For research and education only. This is not financial advice.
