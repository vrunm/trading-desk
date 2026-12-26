"""Black-Scholes-Merton prices and Greeks for European index options, with a skewed volatility."""
import numpy as np
from scipy.special import ndtr

SKEW_SLOPE, SKEW_CURVE = -0.4, 1.0  # assumed shape: puts below the money cost more
MIN_VOL = 0.05
VOL_WINDOW = 30


def atm_vol(close):
    """Annualised volatility of the last 30 daily log returns."""
    returns = np.diff(np.log(np.asarray(close, dtype=float)[-VOL_WINDOW - 1:]))
    return max(float(returns.std(ddof=1) * np.sqrt(252)), MIN_VOL) if len(returns) > 1 else MIN_VOL


def skewed_vol(atm, strike, spot):
    moneyness = np.log(strike / spot)
    return np.maximum(atm + SKEW_SLOPE * moneyness + SKEW_CURVE * moneyness ** 2, MIN_VOL)


def price_greeks(spot, strike, years, rate, dividend, vol, kind):
    """Per index point. theta is per calendar day, vega per 1 point of volatility.

    At expiry (years <= 0) the price is the intrinsic value.
    """
    sign = 1 if kind == "call" else -1
    if years <= 0:
        intrinsic = max(sign * (spot - strike), 0.0)
        return {"price": intrinsic, "delta": float(sign) if intrinsic > 0 else 0.0,
                "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    spread = vol * np.sqrt(years)
    d1 = (np.log(spot / strike) + (rate - dividend + vol ** 2 / 2) * years) / spread
    d2 = d1 - spread
    carried = spot * np.exp(-dividend * years)
    discounted = strike * np.exp(-rate * years)
    density = np.exp(-d1 ** 2 / 2) / np.sqrt(2 * np.pi)
    theta = (-carried * density * vol / (2 * np.sqrt(years))
             - sign * rate * discounted * ndtr(sign * d2)
             + sign * dividend * carried * ndtr(sign * d1))
    return {"price": float(sign * (carried * ndtr(sign * d1) - discounted * ndtr(sign * d2))),
            "delta": float(sign * np.exp(-dividend * years) * ndtr(sign * d1)),
            "gamma": float(np.exp(-dividend * years) * density / (spot * spread)),
            "theta": float(theta / 365),
            "vega": float(carried * density * np.sqrt(years) / 100)}
