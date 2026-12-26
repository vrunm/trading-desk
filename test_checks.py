import math
import unittest
from datetime import date, timedelta
from unittest import mock

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from data.checks import price_problems, trade_problems
from quant.measures import measures
from strategies.ma_crossover import backtest


def table_differences(expected, actual, tolerance=1e-9):
    """Every cell that differs between two tables, in words (the idea behind Tablasco)."""
    if list(expected.columns) != list(actual.columns) or list(expected.index) != list(actual.index):
        return [f"shape: expected {list(expected.index)} x {list(expected.columns)}, "
                f"got {list(actual.index)} x {list(actual.columns)}"]
    return [f"row {row}, column {column}: expected {expected.at[row, column]}, "
            f"got {actual.at[row, column]}"
            for row in expected.index for column in expected.columns
            if not math.isclose(expected.at[row, column], actual.at[row, column],
                                rel_tol=0, abs_tol=tolerance)]


class Reconciliation(unittest.TestCase):
    def test_backtest_matches_a_hand_worked_table(self):
        curves, trades = backtest(pd.Series([10.0, 10.0, 10.0, 20.0, 30.0, 15.0]), 1, 3, 0.01)
        # Out on day 3. Buy at its close, paying 1%: +50% then -50%.
        expected = pd.DataFrame({"strategy": [1.0, 1.485, 0.7425],
                                 "buy and hold": [1.98, 2.97, 1.485]}, index=[3, 4, 5])
        self.assertEqual(table_differences(expected, curves), [])
        self.assertEqual(trades, 1)

    def test_a_difference_is_named(self):
        expected = pd.DataFrame({"net": [1.0, 2.0]})
        actual = pd.DataFrame({"net": [1.0, 2.5]})
        self.assertEqual(table_differences(expected, actual),
                         ["row 1, column net: expected 2.0, got 2.5"])


class LookAhead(unittest.TestCase):
    def test_later_prices_do_not_change_earlier_results(self):
        close = pd.Series(100 * np.exp(np.random.default_rng(0).normal(0, 0.02, 300).cumsum()))
        changed = close.copy()
        changed.iloc[200:] *= np.linspace(0.5, 1.5, 100)
        before, _ = backtest(close, 5, 60, 0.001, close * 0 + 0.0002, 2.0, 0.05)
        after, _ = backtest(changed, 5, 60, 0.001, close * 0 + 0.0002, 2.0, 0.05)
        pd.testing.assert_frame_equal(before.loc[:199], after.loc[:199])
        self.assertFalse(before.loc[200:].equals(after.loc[200:]))


class Measures(unittest.TestCase):
    CURVE = [1.1, 0.99, 1.089]           # +10%, -10%, +10%
    HALF = [1.05, 0.9975, 1.047375]      # +5%, -5%, +5%

    def test_hand_worked_figures(self):
        figures = measures(self.CURVE, self.HALF, 0.042)
        self.assertAlmostEqual(figures["annual return"] / (1.089 ** 84 - 1), 1.0)
        self.assertAlmostEqual(figures["volatility"], 1.833030, 6)
        self.assertAlmostEqual(figures["Sharpe"], 4.559662, 5)
        self.assertAlmostEqual(figures["max drawdown"], -0.1)
        self.assertAlmostEqual(figures["1-day VaR 95%"], 0.08)
        self.assertAlmostEqual(figures["expected shortfall 95%"], 0.1)
        self.assertAlmostEqual(figures["beta"], 2.0)

    def test_never_in_the_market(self):
        figures = measures([1.0, 1.0, 1.0], self.CURVE, 0.04)
        self.assertTrue(math.isnan(figures["Sharpe"]))
        self.assertEqual(figures["max drawdown"], 0.0)
        self.assertEqual(figures["beta"], 0.0)

    def test_first_day_loss_is_counted(self):
        self.assertAlmostEqual(measures([0.9, 0.9], [1.0, 1.0], 0.0)["max drawdown"], -0.1)


def candles(dates, **columns):
    flat = {name: [100.0] * len(dates) for name in ("open", "high", "low", "close")}
    return pd.DataFrame({**flat, **columns}, index=pd.DatetimeIndex(dates))


class PriceChecks(unittest.TestCase):
    DAYS = ["2026-01-05", "2026-01-06"]

    def one(self, data, text):
        problems = price_problems(data)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(text, problems[0])

    def test_clean(self):
        self.assertEqual(price_problems(candles(self.DAYS)), [])

    def test_each_problem(self):
        self.one(candles(self.DAYS, close=[100.0, float("nan")]), "not positive")
        self.one(candles(self.DAYS, high=[100.0, 99.0]), "outside")
        self.one(candles(["2026-01-05", "2026-01-05"]), "repeated")
        self.one(candles(["2026-01-05", "2026-02-05"]), "31 days")
        self.one(candles(self.DAYS, close=[100.0, 130.0], high=[100.0, 130.0]), "+30%")


class TradeChecks(unittest.TestCase):
    TRADE = {"time": "2026-01-05T10:00:00+00:00", "pair": "^GSPC", "side": "buy", "units": "2.0",
             "price": "100.0", "fee": "0.0", "kind": "", "strike": "", "expiry": ""}
    OPTION = {**TRADE, "kind": "call", "strike": "100", "expiry": "2026-02-01"}

    def test_clean_rows_from_the_csv(self):
        worthless = {**self.OPTION, "side": "settle", "price": "0.0"}
        self.assertEqual(trade_problems([self.TRADE, self.OPTION, worthless]), [])

    def test_each_problem(self):
        cases = [({"time": "2026-01-05T10:00:00"}, "time zone"), ({"pair": "XYZ"}, "symbol"),
                 ({"side": "short"}, "side"), ({"units": "-1"}, "units"), ({"price": "0"}, "price"),
                 ({"fee": "abc"}, "fee"), ({"side": "settle"}, "only an option")]
        for change, text in cases:
            problems = trade_problems([{**self.TRADE, **change}])
            self.assertEqual(len(problems), 1, problems)
            self.assertIn(text, problems[0])
        for change, text in [({"kind": "swap"}, "type"), ({"strike": ""}, "strike"),
                             ({"expiry": ""}, "expiry")]:
            self.assertIn(text, trade_problems([{**self.OPTION, **change}])[0])


def fake_prices(last_close=None):
    """Two years of made-up candles ending yesterday, in place of Yahoo Finance."""
    index = pd.bdate_range(end=date.today() - timedelta(days=1), periods=500, tz="America/New_York")
    close = 100 * np.exp(np.random.default_rng(1).normal(0.0003, 0.01, len(index)).cumsum())
    if last_close:
        close[-1] = last_close
    data = pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99, "close": close,
                         "volume": 1000.0}, index=index)
    return lambda symbol: data


class Screen(unittest.TestCase):
    """Renders the whole app, without the network."""

    def render(self, prices):
        with mock.patch("data.loader.fetch_prices", prices), mock.patch.dict("os.environ", clear=True):
            screen = AppTest.from_file("app.py", default_timeout=120).run()
        self.assertEqual([e.value for e in screen.exception], [])
        return screen

    def test_every_tab_renders_with_the_risk_table(self):
        screen = self.render(fake_prices())
        self.assertIn("Risk", [s.value for s in screen.subheader])
        self.assertEqual([e.label for e in screen.expander], [])
        tables = [t.value for t in screen.dataframe if "buy and hold" in t.value.columns]
        self.assertIn("1-day VaR 95%", tables[0].index)

    def test_bad_prices_are_reported_but_do_not_stop_the_app(self):
        screen = self.render(fake_prices(last_close=10_000.0))
        self.assertEqual([e.label for e in screen.expander], ["Price data checks: 1 found"])


if __name__ == "__main__":
    unittest.main()
