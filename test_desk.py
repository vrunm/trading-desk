import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import desk


def gate(**changes):
    order = dict(side="buy", value=1000.0, price=100.0, cash=10_000.0, units=0.0,
                 day_start_equity=10_000.0, max_position=0.25, max_daily_loss=0.03,
                 fee_rate=0.004, stopped=False)
    return desk.check_order(**{**order, **changes})


class RiskGate(unittest.TestCase):
    def test_allows_small_buy(self):
        self.assertIsNone(gate())

    def test_refuses(self):
        self.assertIn("Kill", gate(stopped=True))
        self.assertIn("25%", gate(value=2600.0))
        self.assertIn("Daily loss", gate(cash=9_600.0))
        self.assertIn("cash", gate(value=10_000.0, max_position=1.0))
        self.assertIn("sell more", gate(side="sell", units=1.0))
        self.assertIn("positive", gate(value=float("nan")))
        self.assertIn("positive", gate(value=-5.0))

    def test_can_sell_after_daily_loss_limit(self):
        self.assertIsNone(gate(side="sell", value=100.0, units=1.0, cash=5_000.0))


def order(history, side, value, stopped=False):
    reason, trade = desk.place_order(history, "^GSPC", side, value, 100.0, 100.0,
                                     0.25, 0.03, 0.01, stopped)
    if trade:
        history.append(trade)
    return reason


class Orders(unittest.TestCase):
    def test_round_trip_costs_two_fees(self):
        history = []
        self.assertIsNone(order(history, "buy", 1000.0))
        self.assertIsNone(order(history, "sell", 1000.0))
        cash, units = desk.account(history)
        self.assertAlmostEqual(cash, 9_980.0)
        self.assertAlmostEqual(units, 0.0)

    def test_refused_order_is_not_recorded(self):
        history = []
        self.assertIn("Kill", order(history, "buy", 1000.0, stopped=True))
        self.assertEqual(history, [])

    def test_journal_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            desk.JOURNAL = Path(folder) / "trades.csv"
            history = []
            order(history, "buy", 1000.0)
            desk.save_trade(history[0])
            self.assertEqual(desk.account(desk.load_trades()), desk.account(history))


class Backtest(unittest.TestCase):
    def test_no_look_ahead(self):
        # The signal first turns on at the jump, so the strategy must not earn the jump.
        close = pd.Series([10.0, 10.0, 10.0, 20.0, 20.0])
        curves, trades = desk.backtest(close, 1, 3, 0.0)
        self.assertEqual(curves["strategy"].iloc[-1], 1.0)
        self.assertEqual(curves["buy and hold"].iloc[-1], 2.0)
        self.assertEqual(trades, 1)


class Candles(unittest.TestCase):
    def test_uses_the_exchange_date(self):
        # 01:00 UTC on the 24th is already the 24th in Tokyo, so only that candle is unfinished.
        index = pd.DatetimeIndex(["2026-12-23", "2026-12-24"]).tz_localize("Asia/Tokyo")
        data = pd.DataFrame({"open": [1.0, 2.0], "close": [1.0, 2.0]}, index=index)
        now = datetime(2026, 12, 24, 1, tzinfo=timezone.utc)
        self.assertEqual(list(desk.completed_closes(data, now)), [1.0])


if __name__ == "__main__":
    unittest.main()
