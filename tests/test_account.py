import pytest

from backend.account import initial_accounts


@pytest.mark.parametrize("number,debit_delta", [
    ("1000", 10_000),   # Asset
    ("2000", -10_000),  # Liability
    ("3000", -10_000),  # Equity
    ("4000", -10_000),  # Revenue
    ("6100", 10_000),   # Expense
])
def test_debit_and_credit_are_opposite_and_leave_original_unchanged(number, debit_delta):
    # Example: Debit 10,000 cents to Cash → new balance 10,010,000 cents, original unchanged.
    account = initial_accounts()[number]
    assert account.debit(10_000).balance == 10_000_000 + debit_delta
    assert account.credit(10_000).balance == 10_000_000 - debit_delta
    assert account.balance == 10_000_000
