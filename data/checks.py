"""Checks on prices and on the trade journal. They report problems and never change the data."""
import math
from datetime import date, datetime

from data.loader import BY_SYMBOL

MAX_GAP_DAYS = 14   # longer than the usual holiday closures
MAX_DAILY_MOVE = 0.2
TOLERANCE = 1e-6    # adjusted prices carry rounding noise


def price_problems(data):
    """Problems in a table of daily candles, one line each."""
    problems = []
    days = data.index.date
    for i, (o, h, low, c) in enumerate(zip(data["open"], data["high"], data["low"], data["close"])):
        day = days[i]
        if not all(math.isfinite(x) and x > 0 for x in (o, h, low, c)):
            problems.append(f"{day}: a price is missing or not positive")
            continue
        if h * (1 + TOLERANCE) < max(o, c, low) or low * (1 - TOLERANCE) > min(o, c):
            problems.append(f"{day}: open or close is outside the low to high range")
        if not i:
            continue
        gap = (day - days[i - 1]).days
        if gap <= 0:
            problems.append(f"{day}: date is repeated or out of order")
        elif gap > MAX_GAP_DAYS:
            problems.append(f"{day}: {gap} days since the previous candle")
        previous = data["close"].iloc[i - 1]
        if previous > 0 and abs(c / previous - 1) > MAX_DAILY_MOVE:
            problems.append(f"{day}: close moved {c / previous - 1:+.0%} in one day")
    return problems


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return math.nan
    return number if math.isfinite(number) else math.nan


def _parses(parse, value):
    try:
        return parse(value)
    except (TypeError, ValueError):
        return None


def trade_problems(trades):
    """Problems in journal rows (values may be strings, as read from the CSV file)."""
    problems = []
    for number, trade in enumerate(trades, 1):
        found = []
        when = _parses(datetime.fromisoformat, trade.get("time"))
        if when is None or when.tzinfo is None:
            found.append("time is missing or has no time zone")
        if trade.get("pair") not in BY_SYMBOL:
            found.append("unknown index symbol")
        side, kind = trade.get("side"), trade.get("kind")
        if side not in ("buy", "sell", "settle"):
            found.append("unknown side")
        if not _number(trade.get("units")) > 0:
            found.append("units must be positive")
        price = _number(trade.get("price"))
        # An option that expires worthless settles at 0.
        if not (price > 0 or (side == "settle" and price == 0)):
            found.append("bad price")
        if not _number(trade.get("fee")) >= 0:
            found.append("bad fee")
        if kind:
            if kind not in ("call", "put"):
                found.append("unknown option type")
            if not _number(trade.get("strike")) > 0:
                found.append("option has no strike")
            if _parses(date.fromisoformat, trade.get("expiry")) is None:
                found.append("option has no expiry date")
        elif side == "settle":
            found.append("only an option can settle")
        problems += [f"Trade {number}: {text}" for text in found]
    return problems
