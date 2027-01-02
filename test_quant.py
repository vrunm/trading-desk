import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import app
from data.loader import METADATA
from execution.friction import IDEAL, institutional
from execution.ledger import (account, drawdown_breached, place_option, place_order, positions,
                              settlements, summary)
from quant import stochastic
from quant.options_bs import price_greeks, skewed_vol
from risk.gate import check_order
from strategies import ou_pairs
from strategies.ma_crossover import backtest

NOW = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)


def candles(close, start="2023-01-02"):
    close = np.asarray(close, dtype=float)
    index = pd.bdate_range(start, periods=len(close), tz="America/New_York")
    opens = np.r_[close[0], close[:-1]] * 1.001
    return pd.DataFrame({"open": opens, "high": close * 1.01, "low": close * 0.99,
                         "close": close}, index=index)


def cointegrated(days=600, seed=1):
    rng = np.random.default_rng(seed)
    base = np.log(100) + rng.normal(0, 0.01, days).cumsum()
    noise = np.zeros(days)
    for i in range(1, days):
        noise[i] = 0.85 * noise[i - 1] + rng.normal(0, 0.01)
    return candles(np.exp(base + noise)), candles(np.exp(base))


class Frictions(unittest.TestCase):
    def test_slippage_grows_with_range(self):
        friction = institutional(0.0)
        self.assertAlmostEqual(friction.slip(101.0, 100.0, 100.0, 1), 6e-4)  # 1 + 500 x 1% bps
        self.assertEqual(IDEAL.slip(101.0, 100.0, 100.0, 1), 0.0)

    def test_institutional_backtest_returns_less(self):
        data = candles(100 * np.exp(np.random.default_rng(0).normal(0.0005, 0.01, 600).cumsum()))
        friction = institutional(0.0005)
        slip = friction.slip(data["high"], data["low"], data["close"], 1)
        for leverage in (1.0, 3.0):
            ideal, _ = backtest(data["close"], 20, 100, 0.0, None, leverage)
            real, _ = backtest(data["close"], 20, 100, friction.fee_rate, slip, leverage,
                               friction.financing_rate(0.04))
            self.assertLess(real["strategy"].iloc[-1], ideal["strategy"].iloc[-1])


class Gate(unittest.TestCase):
    def test_option_delta_counts_towards_the_position_cap(self):
        order = dict(side="buy", value=50.0, price=100.0, cash=10_000.0, units=0.0,
                     day_start_equity=10_000.0, max_position=0.25, max_daily_loss=0.03,
                     fee_rate=0.0, stopped=False)
        self.assertIsNone(check_order(**order, new_exposure=2_000.0))
        self.assertIn("25%", check_order(**order, new_exposure=3_000.0))
        self.assertIn("25%", check_order(**order, option_exposure=2_480.0))

    def test_theta_counts_towards_the_daily_loss(self):
        order = ("buy", 100.0, 100.0, 9_750.0, 0.0, 10_000.0, 0.25, 0.03, 0.0, False)
        self.assertIsNone(check_order(*order))
        self.assertIn("Daily loss", check_order(*order, theta=-60.0))

    def test_drawdown_lock_blocks_buys_but_not_sells(self):
        buy = ("buy", 100.0, 100.0, 10_000.0, 5.0, 10_000.0, 1.0, 0.2, 0.0, False)
        self.assertIn("drawdown", check_order(*buy, locked=True))
        self.assertIsNone(check_order("sell", *buy[1:], locked=True))

    def test_lock_stays_on_after_a_recovery(self):
        data = candles([100.0, 100.0, 50.0, 100.0, 100.0], start="2026-05-25")
        trade = {"time": "2026-05-25T21:00:00+00:00", "pair": "^GSPC", "side": "buy",
                 "units": 50.0, "price": 100.0, "fee": 0.0}
        self.assertTrue(drawdown_breached([trade], data["close"], 100.0, 0.15, NOW))
        self.assertFalse(drawdown_breached([trade], data["close"], 100.0, 0.30, NOW))


class Accounts(unittest.TestCase):
    def test_borrowed_cash_accrues_interest(self):
        trade = {"time": "2025-06-01T12:00:00+00:00", "pair": "^GSPC", "side": "buy",
                 "units": 200.0, "price": 100.0, "fee": 0.0, "rate": 0.05}
        cash, _ = account([trade], NOW)
        self.assertAlmostEqual(cash, -10_500.0)

    def test_fill_is_worse_than_the_level(self):
        _, trade = place_order([], "^GSPC", "buy", 1000.0, 100.0, 100.0, 0.25, 0.03, 0.0, False,
                               slip=0.001, now=NOW)
        self.assertAlmostEqual(trade["price"], 100.1)


class Options(unittest.TestCase):
    def test_reference_price_and_put_call_parity(self):
        self.assertAlmostEqual(price_greeks(100, 100, 1, 0.05, 0.0, 0.2, "call")["price"], 10.4506, 3)
        call = price_greeks(100, 110, 0.5, 0.05, 0.03, 0.25, "call")
        put = price_greeks(100, 110, 0.5, 0.05, 0.03, 0.25, "put")
        forward = 100 * np.exp(-0.03 * 0.5) - 110 * np.exp(-0.05 * 0.5)
        self.assertAlmostEqual(call["price"] - put["price"], forward)
        self.assertAlmostEqual(call["delta"] - put["delta"], np.exp(-0.03 * 0.5))

    def test_greeks_match_finite_differences(self):
        args = dict(spot=100.0, strike=95.0, years=0.25, rate=0.04, dividend=0.02, vol=0.3)

        def price(**changes):
            return price_greeks(**{**args, **changes}, kind="put")["price"]

        greeks = price_greeks(**args, kind="put")
        self.assertAlmostEqual(greeks["delta"], (price(spot=100.01) - price(spot=99.99)) / 0.02, 5)
        self.assertAlmostEqual(greeks["vega"], (price(vol=0.3001) - price(vol=0.2999)) / 0.02, 5)
        self.assertAlmostEqual(greeks["theta"],
                               (price(years=0.2499) - price(years=0.2501)) / 0.0002 / 365, 5)

    def test_puts_below_the_money_cost_more_volatility(self):
        self.assertGreater(skewed_vol(0.2, 90, 100), skewed_vol(0.2, 100, 100))
        self.assertGreaterEqual(skewed_vol(0.0, 130, 100), 0.05)

    def buy(self, history, kind="call", contracts=0.1):
        reason, trade = place_option(history, "^GSPC", "buy", kind, 100.0, "2026-06-05", contracts,
                                     100.0, 100.0, 0.2, 1.0, 0.2, 0.0, False, now=NOW)
        if trade:
            history.append(trade)
        return reason

    def test_buy_mark_and_settle_once(self):
        history = []
        self.assertIsNone(self.buy(history))
        cash, units = account(history, NOW)
        self.assertEqual(units, 0.0)  # an option is not an index holding
        self.assertLess(cash, 10_000.0)
        state = summary(history, METADATA["S&P 500"], 100.0, 0.2, NOW)
        self.assertAlmostEqual(state["equity"], 10_000.0, 6)
        closes = candles([100, 100, 100, 100, 108, 130], start="2026-06-01")["close"]
        self.assertEqual(settlements(history, closes.iloc[:4]), [])  # expiry not yet complete
        rows = settlements(history, closes)
        self.assertEqual([(r["side"], r["price"]) for r in rows], [("settle", 8.0)])
        history += rows
        self.assertEqual(positions(history), {})
        self.assertEqual(settlements(history, closes), [])
        self.assertAlmostEqual(account(history, NOW)[0], cash + 8.0 * 0.5)  # 0.1 x $5 a point

    def test_cannot_sell_what_is_not_held_and_cap_applies(self):
        reason, _ = place_option([], "^GSPC", "sell", "put", 100.0, "2026-06-05", 1.0, 100.0, 100.0,
                                 0.2, 0.25, 0.03, 0.0, False, now=NOW)
        self.assertIn("sell more", reason)
        self.assertIn("100%", self.buy([], contracts=100.0))


class Journal(unittest.TestCase):
    def test_old_journal_is_upgraded(self):
        with tempfile.TemporaryDirectory() as folder:
            app.JOURNAL = Path(folder) / "trades.csv"
            app.JOURNAL.write_text("time,pair,side,units,price,fee\n"
                                   "2026-01-05T10:00:00+00:00,^GSPC,buy,2.0,100.0,1.0\n")
            app.save_trade({"time": "2026-01-06T10:00:00+00:00", "pair": "^GSPC", "side": "buy",
                            "units": 1.0, "price": 5.0, "fee": 0.0, "kind": "call",
                            "strike": 100.0, "expiry": "2026-02-01", "rate": 0.0})
            trades = app.load_trades()
            self.assertEqual(account(trades, NOW), (10_000.0 - 206.0, 2.0))
            self.assertEqual(positions(trades), {("call", 100.0, "2026-02-01"): 1.0})


class MonteCarlo(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        steps = rng.normal(0.0004, 0.01, 252)
        steps[[40, 90, 200]] = [-0.08, -0.07, 0.06]
        self.close = pd.Series(100 * np.exp(np.r_[0, steps.cumsum()]))

    def test_paths_match_the_calibration(self):
        fit = stochastic.calibrate(self.close)
        self.assertGreaterEqual(fit["lambda"], 3)
        for jumps in (True, False):
            paths = stochastic.simulate(fit, 100.0, jumps, paths=20_000)
            self.assertEqual(paths.shape, (252, 20_000))
            self.assertAlmostEqual(np.log(paths[-1] / 100).mean(), fit["mean_log"], 2)

    def test_replay_matches_the_backtest_on_one_path(self):
        path = self.close.iloc[-1] * np.exp(np.random.default_rng(5).normal(0, 0.01, 252).cumsum())
        out = stochastic.replay(self.close, path[:, None], 5, 60, 1.0, 0.001, 0.0, 1.0, 1.0)
        both = pd.Series(np.r_[self.close.iloc[-61:], path])
        curves, _ = backtest(both, 5, 60, 0.001)
        # The backtest charges cost as (1 + r)(1 - c), as does the replay, one day apart.
        self.assertAlmostEqual(out["equity"][0], curves["strategy"].iloc[-1], 6)

    def test_breach_stops_new_entries(self):
        fit = stochastic.calibrate(self.close)
        paths = stochastic.simulate(fit, float(self.close.iloc[-1]))
        args = (self.close, paths, 5, 60, 3.0, 0.001, 0.05, 0.03)
        tight, loose = stochastic.replay(*args, 0.05), stochastic.replay(*args, 0.99)
        self.assertGreater(tight["breach_share"], loose["breach_share"])
        self.assertNotEqual(tight["equity"].mean(), loose["equity"].mean())


class Pairs(unittest.TestCase):
    def test_trades_a_cointegrated_pair(self):
        a, b = cointegrated()
        _, run = ou_pairs.run_pair(a, b)
        self.assertTrue((run["position"] != 0).any())

    def test_no_look_ahead(self):
        a, b = cointegrated()
        _, before = ou_pairs.run_pair(a, b)
        changed = a.copy()
        changed.iloc[450:] *= 1.5
        _, after = ou_pairs.run_pair(changed, b)
        day = a.index[449].tz_localize(None).normalize()
        pd.testing.assert_frame_equal(before.loc[:day], after.loc[:day])

    def test_delayed_fill_earns_from_the_next_open_and_shorts_pay_borrow(self):
        flat = candles([100.0] * 4)
        a = flat.assign(open=[99.0, 101.0, 105.0, 111.0], close=[100.0, 100.0, 110.0, 110.0])
        prices = ou_pairs.align(a, flat.assign(open=[99.0, 101.0, 99.0, 101.0]))
        run = pd.DataFrame({"weight_a": [0, 0.5, 0.5, 0.5], "weight_b": [0, -0.5, -0.5, -0.5]},
                           index=prices.index)
        free = ou_pairs.returns(prices, run, IDEAL, (0, 0), True)
        self.assertAlmostEqual(free["net"].iloc[2], 0.5 * (110 / 105 - 1) - 0.5 * (100 / 99 - 1))
        same_close = ou_pairs.returns(prices, run, IDEAL, (0, 0), False)
        self.assertAlmostEqual(same_close["net"].iloc[2], 0.5 * 0.1)
        paid = ou_pairs.returns(prices, run, institutional(0.0, 0.0252), (0, 0), True)
        self.assertAlmostEqual(free["net"].iloc[3] - paid["net"].iloc[3], 0.5 * 0.0001)

    def test_zero_open_fills_at_that_days_close(self):
        flat = candles([100.0] * 4)
        a = flat.assign(open=[99.0, 101.0, 0.0, 111.0], close=[100.0, 100.0, 110.0, 110.0])
        prices = ou_pairs.align(a, flat.assign(open=[99.0, 101.0, 99.0, 101.0]))
        run = pd.DataFrame({"weight_a": [0.5, -0.5, -0.5, -0.5], "weight_b": [0.0] * 4},
                           index=prices.index)
        free = ou_pairs.returns(prices, run, IDEAL, (0, 0), True)
        # Day 2 has no open: the old +0.5 is held to the close, and the switch to -0.5 fills there.
        self.assertAlmostEqual(free["net"].iloc[2], 0.5 * 0.1)
        self.assertAlmostEqual(free["net"].iloc[3], -0.5 * (111 / 110 - 1) - 0.5 * (110 / 111 - 1))
        paid = ou_pairs.returns(prices, run, institutional(0.0, 0.0252), (0, 0), True)
        # The short starts at day 2's close, so that day pays no borrow. It pays only slippage on a
        # switch of 1.0, from the day before's 2% range: 500 x 0.02 = 10 bps.
        self.assertAlmostEqual(free["net"].iloc[2] - paid["net"].iloc[2], 0.001)

    def test_only_same_close_exchanges_fill_at_once(self):
        close = {name: meta.close_utc for name, meta in METADATA.items()}
        self.assertFalse(ou_pairs.delayed(close["DAX (Germany)"], close["CAC 40 (France)"]))
        self.assertTrue(ou_pairs.delayed(close["S&P 500"], close["Nikkei 225 (Japan)"]))
        self.assertTrue(ou_pairs.delayed(close["Nikkei 225 (Japan)"], close["Nifty 50 (India)"]))
        self.assertTrue(ou_pairs.delayed(close["Nikkei 225 (Japan)"], close["TAIEX (Taiwan)"]))


if __name__ == "__main__":
    unittest.main()
