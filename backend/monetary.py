"""Exact monetary helpers used by investigation accounting."""
from decimal import Decimal, InvalidOperation


def to_paise(value):
    """Convert rupees to paise; reject values with fractional paise."""
    try:
        value = Decimal(str(value))
        if not value.is_finite() or value < 0:
            raise ValueError("amount must be finite and nonnegative")
        scaled = value * 100
        if scaled != scaled.to_integral_value():
            raise ValueError("amount has fractional paise")
        return int(scaled)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("invalid monetary amount") from exc


def rupees(paise):
    return float(Decimal(paise) / Decimal(100))


def allocate_proportionally(debit, balance, buckets):
    """Allocate paise by largest remainder, deterministically, without exceeding buckets.

    Untracked balance is a separate residual bucket. The total allocation equals the
    debit; ties are broken by a stable string representation of the bucket key.
    """
    if not isinstance(debit, int) or not isinstance(balance, int) or not 0 <= debit <= balance:
        raise ValueError("debit must be between zero and balance")
    if any(not isinstance(v, int) or v < 0 for v in buckets.values()):
        raise ValueError("invalid bucket balance")
    tracked = sum(buckets.values())
    if tracked > balance:
        raise ValueError("bucket balances exceed ledger balance")
    if balance == 0:
        return {key: 0 for key in buckets}
    weights = list(buckets.items()) + [(None, balance - tracked)]
    raw = [(key, debit * value // balance, debit * value % balance, value)
           for key, value in weights]
    remainder = debit - sum(part for _, part, _, _ in raw)
    order = sorted(range(len(raw)), key=lambda i: (-raw[i][2], str(raw[i][0])))
    result = {key: part for key, part, _, _ in raw}
    for i in order:
        if remainder == 0:
            break
        key, _, _, capacity = raw[i]
        if result[key] < capacity:
            result[key] += 1
            remainder -= 1
    if remainder:
        raise ArithmeticError("could not allocate debit exactly")
    result.pop(None)
    return result
