"""The risk gate. The breach checks take numbers or NumPy arrays, so stress tests share them."""
import math


def daily_loss_hit(equity, day_start_equity, max_daily_loss, theta=0.0):
    """theta is one day of option time decay, a negative number of dollars."""
    return equity + theta <= day_start_equity * (1 - max_daily_loss)


def drawdown_hit(equity, peak, max_drawdown):
    return equity <= peak * (1 - max_drawdown)


def check_order(side, value, price, cash, units, day_start_equity,
                max_position, max_daily_loss, fee_rate, stopped, *,
                option_value=0.0, option_exposure=0.0, new_exposure=None, theta=0.0,
                locked=False, initial_margin=0.0, maintenance_margin=0.0):
    """Returns the reason an order is refused, or None if it is allowed.

    units * price is always the index holding. value is the money traded. For an option buy,
    value is the premium and new_exposure its delta-equivalent exposure. option_value and
    option_exposure describe the options already held.
    """
    if stopped:
        return "Kill switch is on."
    if side not in ("buy", "sell"):
        return "Unknown side."
    if not (math.isfinite(value) and value > 0 and math.isfinite(price) and price > 0):
        return "Order value and price must be positive numbers."
    if side == "sell":
        # Selling lowers risk, so no limit blocks it.
        return "You cannot sell more than you hold." if value > units * price + 0.01 else None
    if locked:
        return "Maximum drawdown was breached. New entries are locked."
    is_option = new_exposure is not None
    equity = cash + units * price + option_value
    if daily_loss_hit(equity, day_start_equity, max_daily_loss, theta):
        return "Daily loss limit reached. No more buys today (UTC)."
    fee = value * fee_rate
    # Above 100% the account may borrow for the index, but an option premium is paid in full.
    if (is_option or max_position <= 1) and value + fee > cash + 0.01:
        return "Not enough cash."
    held = units * price + option_exposure
    exposure = held + (new_exposure if is_option else value)
    if exposure > max_position * (equity - fee) + 0.01:
        return f"Position would exceed {max_position:.0%} of equity."
    if held * maintenance_margin > equity:
        return "Below maintenance margin. Reduce the position first."
    if exposure * initial_margin > equity - fee:
        return "Not enough equity for the initial margin."
    return None
