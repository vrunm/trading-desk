import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import app
from data.loader import completed_closes, day_open
from execution.ledger import account, place_order
from risk.gate import check_order
from strategies.ma_crossover import FAST_GRID, SLOW_GRID, backtest, settings_surface


def gate(**changes):
    order = dict(side="buy", value=1000.0, price=100.0, cash=10_000.0, units=0.0,
                 day_start_equity=10_000.0, max_position=0.25, max_daily_loss=0.03,
                 fee_rate=0.004, stopped=False)
    return check_order(**{**order, **changes})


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
    reason, trade = place_order(history, "^GSPC", side, value, 100.0, 100.0,
                                     0.25, 0.03, 0.01, stopped)
    if trade:
        history.append(trade)
    return reason


class Orders(unittest.TestCase):
    def test_round_trip_costs_two_fees(self):
        history = []
        self.assertIsNone(order(history, "buy", 1000.0))
        self.assertIsNone(order(history, "sell", 1000.0))
        cash, units = account(history)
        self.assertAlmostEqual(cash, 9_980.0)
        self.assertAlmostEqual(units, 0.0)

    def test_refused_order_is_not_recorded(self):
        history = []
        self.assertIn("Kill", order(history, "buy", 1000.0, stopped=True))
        self.assertEqual(history, [])

    def test_journal_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            app.JOURNAL = Path(folder) / "trades.csv"
            history = []
            order(history, "buy", 1000.0)
            app.save_trade(history[0])
            self.assertEqual(account(app.load_trades()), account(history))


class Backtest(unittest.TestCase):
    def test_no_look_ahead(self):
        # The signal first turns on at the jump, so the strategy must not earn the jump.
        close = pd.Series([10.0, 10.0, 10.0, 20.0, 20.0])
        curves, trades = backtest(close, 1, 3, 0.0)
        self.assertEqual(curves["strategy"].iloc[-1], 1.0)
        self.assertEqual(curves["buy and hold"].iloc[-1], 2.0)
        self.assertEqual(trades, 1)


class Candles(unittest.TestCase):
    def test_uses_the_exchange_date(self):
        # 01:00 UTC on the 24th is already the 24th in Tokyo, so only that candle is unfinished.
        index = pd.DatetimeIndex(["2026-12-23", "2026-12-24"]).tz_localize("Asia/Tokyo")
        data = pd.DataFrame({"open": [1.0, 2.0], "close": [1.0, 2.0]}, index=index)
        now = datetime(2026, 12, 24, 1, tzinfo=timezone.utc)
        self.assertEqual(list(completed_closes(data, now)), [1.0])

    def test_a_zero_open_today_values_holdings_at_the_previous_close(self):
        index = pd.DatetimeIndex(["2026-12-23", "2026-12-24"], tz="UTC")
        data = pd.DataFrame({"open": [90.0, 0.0], "close": [100.0, 95.0]}, index=index)
        self.assertEqual(day_open(data, datetime(2026, 12, 24, 12, tzinfo=timezone.utc)), 100.0)


class Charts(unittest.TestCase):
    def test_profile_keeps_all_volume(self):
        data = pd.DataFrame({"low": [10.0, 15.0, 20.0], "high": [20.0, 15.0, 30.0],
                             "volume": [100.0, 50.0, 10.0]})
        profile = app.volume_profile(data, bins=4)
        self.assertEqual(list(profile["price"]), [12.5, 17.5, 22.5, 27.5])
        self.assertEqual(list(profile["volume"]), [50.0, 100.0, 5.0, 5.0])

    def test_averages_skip_the_unfinished_day(self):
        today = pd.Timestamp.now(tz="UTC").normalize()
        index = pd.date_range(end=today, periods=4)
        data = pd.DataFrame({c: [1.0, 2.0, 3.0, 4.0] for c in ("open", "high", "low", "close")}, index=index)
        candles, (fast, slow) = app.candle_series(data, 2, 3)
        self.assertEqual(len(candles), 4)
        self.assertEqual([p["value"] for p in fast], [1.5, 2.5])
        self.assertEqual([p["value"] for p in slow], [2.0])

    def test_surface_cells_share_a_start_date(self):
        # A jump before the common start must not count for any setting.
        close = pd.Series([1.0] * 100 + [50.0] * 150)
        surface = settings_surface(close, 0.0)
        self.assertEqual(surface.shape, (len(SLOW_GRID), len(FAST_GRID)))
        self.assertTrue((surface == 0).all().all())


if __name__ == "__main__":
    unittest.main()
