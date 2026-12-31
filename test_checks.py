import math
import unittest
from datetime import date, timedelta
from unittest import mock

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

import command

from data.checks import price_problems, trade_problems
from quant.indicators import atr, macd, rsi
from quant.measures import measures
from strategies import bollinger, momentum, ou_pairs, supertrend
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


class Bollinger(unittest.TestCase):
    CLOSE = pd.Series([10.0, 10.0, 10.0, 7.0, 8.0, 12.0, 6.0])

    def test_enters_below_the_band_and_stays_until_the_middle(self):
        self.assertEqual(list(bollinger.signal(self.CLOSE, 3, 1.0)), [0, 0, 0, 1, 1, 0, 1])

    def test_backtest_matches_a_hand_worked_table(self):
        curves, trades = bollinger.backtest(self.CLOSE, 3, 1.0, 3, 0.01)
        # Buy at the close of 7, paying 1%, hold through 8, sell at the close of 12, paying 1%.
        expected = pd.DataFrame({"strategy": [1.0, 8 / 7 * 0.99, 8 / 7 * 0.99 * 1.5,
                                              8 / 7 * 0.99 * 1.5 * 0.99],
                                 "buy and hold": [0.693, 0.792, 1.188, 0.594]}, index=[3, 4, 5, 6])
        self.assertEqual(table_differences(expected, curves), [])
        self.assertEqual(trades, 2)

    def test_no_look_ahead(self):
        close = pd.Series(100 * np.exp(np.random.default_rng(0).normal(0, 0.02, 300).cumsum()))
        changed = close.copy()
        changed.iloc[200:] *= np.linspace(0.5, 1.5, 100)
        before, _ = bollinger.backtest(close, 20, 2.0, 60, 0.001)
        after, _ = bollinger.backtest(changed, 20, 2.0, 60, 0.001)
        pd.testing.assert_frame_equal(before.loc[:199], after.loc[:199])
        self.assertTrue(bollinger.signal(close, 20, 2.0).iloc[60:199].any())
        self.assertFalse(before.loc[200:].equals(after.loc[200:]))


def random_candles(days=300):
    rng = np.random.default_rng(0)
    close = pd.Series(100 * np.exp(rng.normal(0, 0.02, days).cumsum()))
    return pd.DataFrame({"high": close * (1 + rng.uniform(0, 0.02, days)),
                         "low": close * (1 - rng.uniform(0, 0.02, days)), "close": close})


class Momentum(unittest.TestCase):
    CLOSE = pd.Series([10.0, 11.0, 12.0, 9.0, 8.0, 13.0])

    def test_holds_when_above_the_close_lookback_days_ago(self):
        self.assertEqual(list(momentum.signal(self.CLOSE, 2)), [0, 0, 1, 0, 0, 1])

    def test_backtest_matches_a_hand_worked_table(self):
        curves, trades = momentum.backtest(self.CLOSE, 2, 3, 0.01)
        # Buy at the close of 12, paying 1%, fall to 9, sell there, paying 1%.
        expected = pd.DataFrame({"strategy": [0.7425, 0.735075, 0.735075],
                                 "buy and hold": [0.7425, 0.66, 1.0725]}, index=[3, 4, 5])
        self.assertEqual(table_differences(expected, curves), [])
        self.assertEqual(trades, 2)

    def test_no_look_ahead(self):
        close = random_candles()["close"]
        changed = close.copy()
        changed.iloc[200:] *= np.linspace(0.5, 1.5, 100)
        before, _ = momentum.backtest(close, 60, 61, 0.001)
        after, _ = momentum.backtest(changed, 60, 61, 0.001)
        pd.testing.assert_frame_equal(before.loc[:199], after.loc[:199])
        self.assertFalse(before.loc[200:].equals(after.loc[200:]))


class Supertrend(unittest.TestCase):
    CLOSE = pd.Series([10.0, 10.0, 10.0, 14.0, 15.0, 8.0, 7.0])
    DATA = pd.DataFrame({"high": CLOSE + 1, "low": CLOSE - 1, "close": CLOSE})

    def test_atr_by_hand(self):
        # True ranges from the second day: 2, 2, 5, 2, 8, 2
        values = atr(self.DATA["high"], self.DATA["low"], self.CLOSE, 2)
        self.assertTrue(values.iloc[:2].isna().all())
        self.assertEqual(list(values.iloc[2:]), [2.0, 3.5, 2.75, 5.375, 3.6875])

    def test_turns_up_and_down(self):
        # Up: 14 closes above the upper band of 12. Down: 8 closes below the lower band, which
        # stays at 12.25 although that day's own band is 2.625.
        self.assertEqual(list(supertrend.signal(self.DATA, 2, 1.0)), [0, 0, 0, 1, 1, 0, 0])

    def test_no_look_ahead(self):
        data = random_candles()
        changed = data.copy()
        changed.iloc[200:] = changed.iloc[200:].mul(np.linspace(0.5, 1.5, 100), axis=0)
        before, _ = supertrend.backtest(data, 10, 3.0, 60, 0.001)
        after, _ = supertrend.backtest(changed, 10, 3.0, 60, 0.001)
        pd.testing.assert_frame_equal(before.loc[:199], after.loc[:199])
        self.assertTrue(supertrend.signal(data, 10, 3.0).iloc[60:199].any())
        self.assertFalse(before.loc[200:].equals(after.loc[200:]))


class Indicators(unittest.TestCase):
    def test_rsi_by_hand(self):
        values = rsi(pd.Series([10.0, 12.0, 11.0, 14.0]), 2)
        self.assertTrue(values.iloc[:2].isna().all())
        self.assertAlmostEqual(values.iloc[2], 200 / 3)   # average gain 1, loss 0.5
        self.assertAlmostEqual(values.iloc[3], 800 / 9)   # average gain 2, loss 0.25

    def test_rsi_edges(self):
        self.assertEqual(rsi(pd.Series([1.0, 2.0, 3.0]), 2).iloc[-1], 100.0)
        self.assertTrue(rsi(pd.Series([1.0, 1.0, 1.0]), 2).isna().all())
        self.assertTrue(rsi(pd.Series([1.0, 2.0]), 14).isna().all())

    def test_macd_by_hand(self):
        line, smoothed = macd(pd.Series([10.0, 12.0, 14.0]), 1, 3, 3)
        self.assertEqual(list(line), [0.0, 1.0, 1.5])
        self.assertEqual(list(smoothed), [0.0, 0.5, 1.0])

    def test_rolling_correlation_by_hand(self):
        closes = {"a": [100.0, 110.0, 99.0, 108.9], "b": [100.0, 120.0, 96.0, 105.6]}
        prices = pd.concat({leg: pd.DataFrame({"close": c}) for leg, c in closes.items()}, axis=1)
        values = ou_pairs.rolling_correlation(prices, 3)
        self.assertTrue(values.iloc[:3].isna().all())
        self.assertAlmostEqual(values.iloc[3], 0.970725, 6)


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

    def test_ewma_volatility_weighs_the_later_day_more(self):
        # +10% then nothing: sqrt(252 x 0.94 x 0.01 / 1.94)
        figures = measures([1.1, 1.1], [1.0, 1.0], 0.0)
        self.assertAlmostEqual(figures["EWMA volatility"], 1.105003, 5)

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


def fake_quotes(symbols):
    return {symbol: (100.0, 1.0) for symbol in symbols}


@mock.patch("data.loader.fetch_quotes", fake_quotes)
class Screen(unittest.TestCase):
    """Renders the whole app, without the network."""

    def test_missing_quotes_do_not_stop_the_app(self):
        def down(symbols):
            raise ValueError("no quotes came back")

        for quotes in (lambda symbols: {}, down):
            with mock.patch("data.loader.fetch_quotes", quotes):
                self.render(fake_prices())

    def test_a_typed_sell_clears_sell_everything(self):
        with mock.patch("data.loader.fetch_prices", fake_prices()), mock.patch.dict("os.environ", clear=True):
            screen = AppTest.from_file("app.py", default_timeout=120).run()
            screen.checkbox(key="sell_all").check().run()
            screen.text_input(key="command").input("sell 200").run()
        self.assertFalse(screen.checkbox(key="sell_all").value)
        self.assertEqual(screen.number_input(key="value").value, 200.0)

    def test_command_bar_fills_the_ticket_and_the_button_places_the_order(self):
        with mock.patch("data.loader.fetch_prices", fake_prices()), mock.patch.dict("os.environ", clear=True):
            screen = AppTest.from_file("app.py", default_timeout=120).run()
            screen.text_input(key="command").input("nifty buy 700").run()
            self.assertEqual(screen.selectbox(key="index").value, "Nifty 50 (India)")
            self.assertEqual(screen.number_input(key="value").value, 700.0)
            self.assertEqual(screen.session_state["trades"], [])  # a command alone never trades
            next(b for b in screen.button if b.label == "Place paper order").click().run()
        self.assertEqual([e.value for e in screen.exception], [])
        self.assertEqual([t["pair"] for t in screen.session_state["trades"]], ["^NSEI"])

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

    def test_bollinger_backtest_renders(self):
        prices = fake_prices()
        with mock.patch("data.loader.fetch_prices", prices), mock.patch.dict("os.environ", clear=True):
            screen = AppTest.from_file("app.py", default_timeout=120).run()
            next(r for r in screen.radio if r.label == "Backtest strategy").set_value(
                "Bollinger mean reversion").run()
        self.assertEqual([e.value for e in screen.exception], [])
        self.assertIn("Band window (days)", [s.label for s in screen.slider])
        self.assertIn("Risk", [s.value for s in screen.subheader])

    def test_momentum_and_supertrend_backtests_render(self):
        prices = fake_prices()
        with mock.patch("data.loader.fetch_prices", prices), mock.patch.dict("os.environ", clear=True):
            screen = AppTest.from_file("app.py", default_timeout=120).run()
            for strategy, control in (("Time-series momentum", "Lookback (days)"),
                                      ("Supertrend", "ATR multiplier")):
                next(r for r in screen.radio if r.label == "Backtest strategy").set_value(strategy).run()
                self.assertEqual([e.value for e in screen.exception], [])
                self.assertIn(control, [s.label for s in screen.slider])
                self.assertIn("Risk", [s.value for s in screen.subheader])

    def test_bad_prices_are_reported_but_do_not_stop_the_app(self):
        screen = self.render(fake_prices(last_close=10_000.0))
        self.assertEqual([e.label for e in screen.expander], ["Price data checks: 1 found"])


class Command(unittest.TestCase):
    NAMES = {"Nifty 50 (India)": "^NSEI", "Nasdaq Composite": "^IXIC", "NYSE Composite": "^NYA"}

    def test_reads_index_side_and_value(self):
        self.assertEqual(command.parse("nsei", self.NAMES), ("Nifty 50 (India)", None, None))
        self.assertEqual(command.parse("Nifty SELL 1,500", self.NAMES), ("Nifty 50 (India)", "sell", 1500.0))
        self.assertEqual(command.parse("buy 5", self.NAMES), (None, "buy", 5.0))

    def test_refuses_unclear_input(self):
        for text in ("composite", "gold", "buy", "buy -5", "buy nan", "buy 5 nifty"):
            with self.assertRaises(ValueError):
                command.parse(text, self.NAMES)


if __name__ == "__main__":
    unittest.main()
