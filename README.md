# Open Trading Desk

A small paper trading desk: live crypto prices, a backtest with fees, and risk limits enforced in code.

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

## Put it online

1. Fork this repo, or use your own copy.
2. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub.
3. Create an app from the repo, branch `main`, file `app.py`.

Leave `DESK_SAVE` unset on a hosted copy, so each visitor gets a separate paper account.

## How it works

| File | What it does |
| --- | --- |
| `app.py` | The Streamlit screen |
| `desk.py` | Prices, strategy, backtest, risk gate, trade journal |
| `test_desk.py` | Tests |

Each market has its own $10,000 paper account. With `DESK_SAVE=1`, trades go to
`paper_trades.csv` and the kill switch is a file named `STOP`. Delete the CSV to start over.

## Limits

- The backtest fills at the daily close and ignores slippage, so real results would be worse.
- Kraken returns about two years of daily candles, which is too little to prove a strategy works.
- `DESK_SAVE=1` is for one person on their own computer: everyone using that server shares the journal.

## Disclaimer

For research and education only. This is not financial advice.
