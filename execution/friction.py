"""Every trading cost in one place. IDEAL charges nothing."""
from typing import NamedTuple

TRADING_DAYS = 252
RANGE_K_BPS = 500.0  # a 1% daily range adds 5 bps of slippage


class Friction(NamedTuple):
    fee_rate: float = 0.0
    slippage: bool = False
    financing_spread: float = 0.0  # over the index's short rate, on borrowed money
    borrow_rate: float = 0.0       # per year, on short legs
    option_spread: float = 0.0     # assumed half spread, as a share of the premium

    def slip(self, high, low, close, base_bps):
        """Share of the price lost on a fill. Works on numbers, arrays and Series."""
        if not self.slippage:
            return close * 0.0
        return (base_bps + RANGE_K_BPS * (high - low) / close) / 10_000

    def financing_rate(self, rate):
        """Yearly cost of borrowed money for an index with this short rate."""
        return rate + self.financing_spread if self.financing_spread else 0.0


IDEAL = Friction()


def institutional(fee_rate, borrow_rate=0.01):
    return Friction(fee_rate, True, 0.01, borrow_rate, 0.02)
