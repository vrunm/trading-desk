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

Run the tests with `python -m unittest`.

## How it works

| File | What it does |
| --- | --- |
| `app.py` | The Streamlit screen |
| `desk.py` | Prices, strategy, backtest, risk gate, trade journal |
| `test_desk.py` | Tests |

Paper trades are saved to `paper_trades.csv` on your machine. Each market has its own
$10,000 paper account. Delete the file to start over.

## Limits

- The backtest fills at the daily close and ignores slippage, so real results would be worse.
- Kraken returns about two years of daily candles, which is too little to prove a strategy works.
- Built to run on your own computer for one person. A shared deployment would share one journal.

## Disclaimer

For research and education only. This is not financial advice.
