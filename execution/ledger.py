"""Paper accounts: trades are the only record, and everything else is replayed from them.

Each index has its own account. For an option row, units is contracts x multiplier (USD per point)
and price is the premium in points, so units * price is dollars, as for the index itself.
"""
import math
from datetime import date, datetime, timezone

from data.loader import BY_SYMBOL, INITIAL_MARGIN, MAINTENANCE_MARGIN
from quant.options_bs import atm_vol, price_greeks, skewed_vol
from risk.gate import check_order, drawdown_hit

START_CASH = 10_000.0
FIELDS = ["time", "pair", "side", "units", "price", "fee", "kind", "strike", "expiry", "rate"]


def stamp(now=None):
    return (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")


def account(trades, now=None):
    """Replay one index's trades into (cash, index units).

    Borrowed cash (below zero) is charged at the rate saved on the latest trade, per calendar day.
    """
    now = now or datetime.now(timezone.utc)
    cash, units, rate, last = START_CASH, 0.0, 0.0, None
    for t in sorted(trades, key=lambda t: t.get("time", "")):
        when = datetime.fromisoformat(t["time"]) if t.get("time") else now
        if last and cash < 0:
            cash += cash * rate * max((when - last).total_seconds(), 0) / (365 * 86_400)
        sign = 1 if t["side"] == "buy" else -1
        if not t.get("kind"):
            units += sign * float(t["units"])
        cash -= sign * float(t["units"]) * float(t["price"]) + float(t["fee"])
        rate, last = float(t.get("rate") or 0), when
    if last and cash < 0:
        cash += cash * rate * max((now - last).total_seconds(), 0) / (365 * 86_400)
    return cash, units


def positions(trades):
    """Open options as {(kind, strike, expiry): units}."""
    held = {}
    for t in trades:
        if t.get("kind"):
            key = (t["kind"], float(t["strike"]), t["expiry"])
            held[key] = held.get(key, 0.0) + (1 if t["side"] == "buy" else -1) * float(t["units"])
    return {key: units for key, units in held.items() if units > 1e-9}


def option_marks(held, meta, spot, atm, today):
    """Each open option with its premium and Greeks per point."""
    rows = []
    for (kind, strike, expiry), units in held.items():
        years = (date.fromisoformat(expiry) - today).days / 365
        greeks = price_greeks(spot, strike, years, meta.rate, meta.dividend,
                              skewed_vol(atm, strike, spot), kind)
        rows.append({"kind": kind, "strike": strike, "expiry": expiry, "units": units, **greeks})
    return rows


def summary(trades, meta, spot, atm, now=None):
    """Cash, holdings, equity and delta-equivalent exposure of one account at these prices."""
    now = now or datetime.now(timezone.utc)
    cash, units = account(trades, now)
    marks = option_marks(positions(trades), meta, spot, atm, now.date())
    option_value = sum(m["units"] * m["price"] for m in marks)
    exposure = abs(units) * spot + sum(abs(m["delta"] * m["units"]) * spot for m in marks)
    return {"cash": cash, "units": units, "options": marks, "option_value": option_value,
            "equity": cash + units * spot + option_value, "exposure": exposure,
            "theta": sum(m["units"] * m["theta"] for m in marks)}


def limits(history, pair, price, day_open, atm, now):
    """What the gate needs to know about one account."""
    meta = BY_SYMBOL[pair]
    trades = [t for t in history if t["pair"] == pair]
    today = now.date().isoformat()
    current = summary(trades, meta, price, atm, now)
    before = [t for t in trades if t["time"][:10] < today]
    start = summary(before, meta, day_open, atm, now)
    return trades, current, start["equity"]


def place_order(history, pair, side, value, price, day_open, max_position, max_daily_loss,
                fee_rate, stopped, *, slip=0.0, financing=0.0, atm=0.2, locked=False, now=None):
    """Run the gate. Returns (refusal reason, None) or (None, paper fill).

    history is every earlier trade; the caller decides where to keep it. A fill is worse than
    price by the slippage share.
    """
    now = now or datetime.now(timezone.utc)
    _, current, day_start = limits(history, pair, price, day_open, atm, now)
    units, cash = current["units"], current["cash"]
    reason = check_order(
        side, value, price, cash, units, day_start, max_position, max_daily_loss,
        fee_rate + slip, stopped, option_value=current["option_value"],
        option_exposure=current["exposure"] - abs(units) * price, theta=current["theta"],
        locked=locked, initial_margin=INITIAL_MARGIN, maintenance_margin=MAINTENANCE_MARGIN)
    if reason:
        return reason, None
    fill = price * (1 + slip if side == "buy" else 1 - slip)
    size = min(value / price, units) if side == "sell" else value / price
    return None, {"time": stamp(now), "pair": pair, "side": side, "units": size, "price": fill,
                  "fee": size * fill * fee_rate, "rate": financing}


def place_option(history, pair, side, kind, strike, expiry, contracts, price, day_open, atm,
                 max_position, max_daily_loss, fee_rate, stopped, *,
                 half_spread=0.0, financing=0.0, locked=False, now=None):
    """Buy an option, or sell one that is held. Returns (reason, None) or (None, paper fill)."""
    now = now or datetime.now(timezone.utc)
    meta = BY_SYMBOL[pair]
    trades, current, day_start = limits(history, pair, price, day_open, atm, now)
    if stopped:
        return "Kill switch is on.", None
    if kind not in ("call", "put") or side not in ("buy", "sell"):
        return "Unknown order.", None
    if not (math.isfinite(contracts) and contracts > 0):
        return "Contracts must be a positive number.", None
    days = (date.fromisoformat(expiry) - now.date()).days
    if days <= 0:
        return "This option has expired.", None
    units = contracts * meta.multiplier
    greeks = price_greeks(price, strike, days / 365, meta.rate, meta.dividend,
                          skewed_vol(atm, strike, price), kind)
    premium = greeks["price"] * (1 + half_spread if side == "buy" else 1 - half_spread)
    if premium <= 0:
        return "This option is worth nothing at these settings.", None
    if side == "sell":
        held = positions(trades).get((kind, float(strike), expiry), 0.0)
        if units > held + 1e-9:
            return "You cannot sell more than you hold.", None
        units = min(units, held)
    else:
        reason = check_order(
            "buy", units * premium, price, current["cash"], current["units"], day_start,
            max_position, max_daily_loss, fee_rate, stopped,
            option_value=current["option_value"],
            option_exposure=current["exposure"] - abs(current["units"]) * price,
            new_exposure=abs(greeks["delta"]) * units * price, theta=current["theta"],
            locked=locked, initial_margin=INITIAL_MARGIN, maintenance_margin=MAINTENANCE_MARGIN)
        if reason:
            return reason, None
    return None, {"time": stamp(now), "pair": pair, "side": side, "units": units, "price": premium,
                  "fee": units * premium * fee_rate, "kind": kind, "strike": strike,
                  "expiry": expiry, "rate": financing}


def settlements(trades, closes):
    """Cash settlement rows for expired options of one index.

    closes are completed candles. An option settles once a later day has completed, at the close on
    or before expiry. Once settled it is no longer held, so running this again adds nothing.
    """
    rows = []
    if closes.empty:
        return rows
    for (kind, strike, expiry), units in positions(trades).items():
        ends = date.fromisoformat(expiry)
        known = closes[closes.index.date <= ends]
        if closes.index[-1].date() < ends or known.empty:
            continue
        level = float(known.iloc[-1])
        intrinsic = max(level - strike if kind == "call" else strike - level, 0.0)
        rows.append({"time": f"{expiry}T23:59:59+00:00", "pair": trades[0]["pair"], "side": "settle",
                     "units": units, "price": intrinsic, "fee": 0.0, "kind": kind,
                     "strike": strike, "expiry": expiry, "rate": trades[-1].get("rate") or 0})
    return rows


def drawdown_breached(trades, closes, price, max_drawdown, now=None):
    """Whether this account's equity ever fell max_drawdown from its peak.

    Replayed over daily closes, so the lock stays on until the journal is cleared.
    """
    if not trades:
        return False
    now = now or datetime.now(timezone.utc)
    meta = BY_SYMBOL[trades[0]["pair"]]
    first = date.fromisoformat(min(t["time"] for t in trades)[:10])
    peak = START_CASH
    days = [(day.date(), float(closes.iloc[i]), i + 1) for i, day in enumerate(closes.index)
            if first <= day.date() < now.date()]
    for day, level, end in days + [(now.date(), price, len(closes))]:
        upto = [t for t in trades if t["time"][:10] <= day.isoformat()]
        moment = min(now, datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=timezone.utc))
        equity = summary(upto, meta, level, atm_vol(closes.iloc[:end]), moment)["equity"]
        peak = max(peak, equity)
        if drawdown_hit(equity, peak, max_drawdown):
            return True
    return False
