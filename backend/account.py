from dataclasses import dataclass, replace
from enum import Enum

from .errors import LedgerError


OPENING_BALANCE_CENTS = 10_000_000  # $100,000.00 per account


class AccountType(str, Enum):
    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    REVENUE = "revenue"
    EXPENSE = "expense"


class Subtype(str, Enum):
    BALANCE_SHEET = "balance_sheet"
    OPERATING_REVENUE = "operating_revenue"
    CONTRA_REVENUE = "contra_revenue"
    COGS = "cogs"
    OPERATING_EXPENSE = "operating_expense"
    OTHER_INCOME = "other_income"


@dataclass(frozen=True)
class Account:
    number: str
    name: str
    type: AccountType
    subtype: Subtype
    is_active: bool = True
    balance: int = OPENING_BALANCE_CENTS

    def debit(self, cents: int) -> "Account":
        # Debit in cents → a new account with the updated balance.
        # Example: Cash at 1,000 cents, debit(250) → new Cash balance of 1,250 cents.
        return self._apply(cents, debit=True)

    def credit(self, cents: int) -> "Account":
        # Credit in cents → a new account with the updated balance.
        # Example: Cash at 1,000 cents, credit(250) → new Cash balance of 750 cents.
        return self._apply(cents, debit=False)

    def _apply(self, cents: int, *, debit: bool) -> "Account":
        # Amount and posting side → updated account, or an error for an invalid manual posting.
        # Example: Cash at 100 cents, _apply(101, debit=False) → INSUFFICIENT_BALANCE.
        if not self.is_active:
            raise LedgerError("INACTIVE_ACCOUNT", f"Account {self.number} is inactive.")
        if cents <= 0:
            raise LedgerError("INVALID_INPUT", "Amount must be positive.", 400)
        return self.apply_net_debit(cents if debit else -cents)

    def balance_change(self, net_debit: int) -> int:
        # Debits minus credits → signed balance change in cents for this account type.
        # Example: Revenue.balance_change(-250) → +250 cents for a credit.
        # Assets and expenses increase with debits. Other types increase with credits.
        if self.type in (AccountType.ASSET, AccountType.EXPENSE):
            return net_debit
        return -net_debit

    def apply_net_debit(self, net_debit: int) -> "Account":
        # Net debit in cents → updated account, or an error if the balance would go negative.
        # Example: Rent at 500 cents, apply_net_debit(-500) → new Rent balance of zero.
        balance = self.balance + self.balance_change(net_debit)
        if balance < 0:
            raise LedgerError("INSUFFICIENT_BALANCE", f"{self.name} would become negative.")
        return replace(self, balance=balance)


def initial_accounts() -> dict[str, Account]:
    # Predefined chart → fresh accounts indexed by account number.
    # Example: initial_accounts()["1000"] → Cash with a balance of 10,000,000 cents.
    accounts = [
        Account("1000", "Cash", AccountType.ASSET, Subtype.BALANCE_SHEET),
        Account("1100", "Accounts Receivable", AccountType.ASSET, Subtype.BALANCE_SHEET),
        Account("1200", "Inventory", AccountType.ASSET, Subtype.BALANCE_SHEET),
        Account("2000", "Accounts Payable", AccountType.LIABILITY, Subtype.BALANCE_SHEET),
        Account("2100", "Deferred Revenue", AccountType.LIABILITY, Subtype.BALANCE_SHEET),
        Account("3000", "Retained Earnings", AccountType.EQUITY, Subtype.BALANCE_SHEET),
        Account("4000", "Product Revenue", AccountType.REVENUE, Subtype.OPERATING_REVENUE),
        Account("4100", "Subscription Revenue", AccountType.REVENUE, Subtype.OPERATING_REVENUE),
        Account("4900", "Sales Returns & Discounts", AccountType.REVENUE, Subtype.CONTRA_REVENUE),
        Account("5000", "Cost of Goods Sold", AccountType.EXPENSE, Subtype.COGS),
        Account("6000", "Salaries", AccountType.EXPENSE, Subtype.OPERATING_EXPENSE),
        Account("6100", "Rent", AccountType.EXPENSE, Subtype.OPERATING_EXPENSE),
        Account("6200", "Software", AccountType.EXPENSE, Subtype.OPERATING_EXPENSE),
        Account("6300", "Marketing (legacy)", AccountType.EXPENSE, Subtype.OPERATING_EXPENSE, is_active=False),
        Account("7000", "Interest Income", AccountType.REVENUE, Subtype.OTHER_INCOME),
    ]
    return {account.number: account for account in accounts}
