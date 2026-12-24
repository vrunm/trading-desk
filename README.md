# Open Trading Desk

Two small Streamlit paper trading desks, each with a backtest and risk limits enforced in code.

| App | What it shows | Data |
| --- | --- | --- |
| `app.py` | Crypto paper trading desk | Kraken |
| `stock_desk/app.py` | Stock and index paper trading desk | Yahoo Finance |

Both desks use Bloomberg Terminal colours, set in `.streamlit/config.toml`: amber on black, green and red
for up and down, and blue for buy and hold. Run the commands below from the repo root so the theme loads.

## Crypto desk

- **Markets:** BTC, ETH and SOL against USD, daily candles from Kraken's public API.
- **Strategy:** moving average crossover, compared with buy and hold.
- **Risk gate:** maximum position size, daily loss limit and a kill switch.
- **Paper only:** no API keys, no accounts, no real orders.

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

## Stock and index desk

```bash
pip install -r stock_desk/requirements.txt
streamlit run stock_desk/app.py
```

Pick one of ten US stocks or a world index. It uses the same strategy and risk gate as the crypto desk.
Trades always last for the browser session only (`DESK_SAVE` has no effect).

An index cannot be bought directly. The paper account applies the index's percentage move to USD and
ignores exchange rates.

## Indices

| Region | Indices |
| --- | --- |
| Americas | S&P 500, Dow Jones, Nasdaq Composite, NYSE Composite, Russell 2000, TSX Composite, Bovespa |
| Europe | FTSE 100, DAX, CAC 40, Euro Stoxx 50, SMI |
| Asia-Pacific | BSE Sensex, Nifty 50, STI (Singapore), Nikkei 225, Hang Seng, Shanghai Composite, KOSPI, ASX 200, TAIEX |

## Put it online

1. Fork this repo, or use your own copy.
2. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub.
3. Create an app from the repo, branch `main`, and the file of the app you want from the table at the top.

Leave `DESK_SAVE` unset on a hosted copy, so each visitor gets a separate paper account.

## How it works

| File | What it does |
| --- | --- |
| `app.py` | The Streamlit screen |
| `desk.py` | Prices, strategy, backtest, risk gate, trade journal |
| `test_desk.py` | Tests |

Each market, stock and index has its own $10,000 paper account. With `DESK_SAVE=1`, trades go to
`paper_trades.csv` and the kill switch is a file named `STOP`. Delete the CSV to start over.

## Limits

- Yahoo Finance access is unofficial, so it can be delayed, fail or rate limit.
- For the ASX 200 during the Australian summer, the daily loss limit can miss that day's move for about an hour a day.
- The backtest fills at the daily close and ignores slippage, so real results would be worse.
- Kraken returns about two years of daily candles, which is too little to prove a strategy works.
- `DESK_SAVE=1` is for one person on their own computer: everyone using that server shares the journal.

## Disclaimer

For research and education only. This is not financial advice.
