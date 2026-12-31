"""The command bar. It only picks an index or fills the order ticket; it never places an order."""
import math


def parse(text, names):
    """Read "nifty", "buy 500" or "nifty sell 200". names maps an index name to its symbol.

    Returns (name or None, side or None, value or None). Raises ValueError with a message for the user.
    """
    words = text.strip().lower().split()
    side = value = None
    for i, word in enumerate(words):
        if word in ("buy", "sell"):
            try:
                value = float(words[i + 1].replace(",", ""))
            except (IndexError, ValueError):
                raise ValueError(f"Write the order value in USD after {word}, such as {word} 500.") from None
            if len(words) > i + 2 or not math.isfinite(value) or value <= 0:
                raise ValueError(f"Use a positive value, and nothing after it: {word} 500.")
            side, words = word, words[:i]
            break
    query = " ".join(words)
    if not query:
        return None, side, value
    exact = [n for n, symbol in names.items() if query in (n.lower(), symbol.lower(), symbol.lower().lstrip("^"))]
    found = exact or [n for n in names if query in n.lower()]
    if len(found) != 1:
        raise ValueError(f"No index matches {query!r}." if not found else
                         f"{query!r} could be: {', '.join(found)}.")
    return found[0], side, value
