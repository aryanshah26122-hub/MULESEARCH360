import pytest

from backend.monetary import allocate_proportionally, to_paise


def test_money_converts_exactly_and_rejects_fractional_paise():
    assert to_paise('100.05') == 10005
    for amount in ('0.001', '-1', 'NaN', 'Infinity'):
        with pytest.raises(ValueError):
            to_paise(amount)


def test_largest_remainder_is_deterministic_and_conserves():
    # Three equally funded buckets share a debit of two paise.
    allocation = allocate_proportionally(2, 3, {'a': 1, 'b': 1, 'c': 1})
    assert allocation == {'a': 1, 'b': 1, 'c': 0}
    assert sum(allocation.values()) == 2


def test_untracked_balance_is_allocated_without_creating_taint():
    assert allocate_proportionally(1, 2, {'a': 1}) == {'a': 0}
    assert allocate_proportionally(100, 200, {'a': 100}) == {'a': 50}
    with pytest.raises(ValueError):
        allocate_proportionally(10, 5, {'a': 5})
