---
name: desk-engineering
description: Rules for changing this trading desk - backtests, risk figures, data checks, costs and tests. Use before adding or changing a strategy, measure, price source or journal column.
---

# Changing the desk

## Run and test

Tests: `python -m unittest -v`. GitHub Actions (`.github/workflows/tests.yml`) runs them on every push.
App: `streamlit run app.py`. The hosted copy redeploys from `main`.

## Rules

- **No look-ahead.** A decision made at one close earns from the next bar at the earliest. Add a test that
  changes later prices and checks that earlier results stay the same (`test_checks.LookAhead`).
- **Completed candles only** for signals and backtests: `data.loader.completed`.
- **Costs** come from `execution/friction.py`. Do not add a cost anywhere else.
- **Numbers need an outside answer.** Test against values worked out by hand or a published reference,
  not values the same code produced. Compare tables with `table_differences` in `test_checks.py`.
- **A curve starts at 1.0 before its first row.** Use `quant.measures.daily_returns`, not `pct_change`,
  or the first day is lost.
- **Checks report, they do not repair** (`data/checks.py`). A new journal column goes in `FIELDS` in
  `execution/ledger.py`, and `trade_problems` if it has a rule.
- **Screen changes** need the render test in `test_checks.Screen`, which replaces Yahoo with made-up prices.
- **Unknown figures** (rates, multipliers, margins) are labelled as assumptions in the README.

## Common problems

- Yahoo Finance fails or rate limits: the app shows the error. Tests never call it.
- Index opens that repeat the previous close cannot be traded: see `stale_open` in `strategies/ou_pairs.py`.
- A new idea from another library: write the small function here first. GS Quant needs no install for
  plain return and risk maths, and parts of it need Goldman Sachs API access.
