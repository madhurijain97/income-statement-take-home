import re
from dataclasses import dataclass
from datetime import date

from .errors import LedgerError


def parse_amount(value: str, *, allow_zero: bool = False) -> int:
    # Decimal USD string → integer cents. Zero is allowed only when requested for a journal line.
    # Example: parse_amount("2.5") → 250.
    value = value.strip()
    if not re.fullmatch(r"[0-9]+(?:[.][0-9]{1,2})?", value):
        raise LedgerError("INVALID_INPUT", "Enter USD with at most two decimal places.", 400)
    # Pad the cents as text so the amount never passes through a float.
    dollars, _, fraction = value.partition(".")
    try:
        cents = int(dollars + fraction.ljust(2, "0"))
    except ValueError:
        raise LedgerError("INVALID_INPUT", "Amount is too large.", 400) from None
    if cents == 0 and not allow_zero:
        raise LedgerError("INVALID_INPUT", "Amount must be positive.", 400)
    return cents


def money(cents: int) -> str:
    # Signed cents → a dollar string with exactly two decimal places.
    # Example: money(-5) → "-0.05".
    dollars, remainder = divmod(abs(cents), 100)
    sign = "-" if cents < 0 else ""
    return f"{sign}{dollars}.{remainder:02d}"


@dataclass(frozen=True)
class JournalLine:
    account: str
    debit: int = 0
    credit: int = 0

    @property
    def net_debit(self) -> int:
        # Line amounts → debit minus credit, in cents.
        # Example: JournalLine("1000", credit=250).net_debit → -250.
        return self.debit - self.credit

    def as_dict(self) -> dict[str, str]:
        # Journal line → API fields with debit and credit formatted as USD strings.
        # Example: JournalLine("6100", 250, 0) → {"account": "6100", "debit": "2.50", "credit": "0.00"}.
        return {
            "account": self.account,
            "debit": money(self.debit),
            "credit": money(self.credit),
        }


@dataclass(frozen=True)
class Transaction:
    id: str
    date: date
    from_account: str
    to_account: str
    amount: int
    description: str = ""

    status = "posted"

    def __post_init__(self):
        # New transaction fields → validation error if the accounts match or the amount is not positive.
        # Example: Credit and debit both on "1000" for 250 cents → SAME_ACCOUNT.
        if self.from_account == self.to_account:
            raise LedgerError("SAME_ACCOUNT", "Select two different accounts.")
        if self.amount <= 0:
            raise LedgerError("INVALID_INPUT", "Amount must be positive.", 400)

    def get_journal_lines(self) -> tuple[JournalLine, JournalLine]:
        # Manual transaction → equal credit and debit lines for the From and To accounts.
        # Example: 250 cents from 1000 to 6100 → credit 1000 by 250 and debit 6100 by 250.
        return (
            JournalLine(self.from_account, credit=self.amount),
            JournalLine(self.to_account, debit=self.amount),
        )

    def as_dict(self) -> dict[str, str]:
        # Manual transaction → API fields with an ISO date and a decimal amount.
        # Example: A 250-cent posting on March 31, 2026 → date="2026-03-31", amount="2.50".
        return {
            "id": self.id,
            "date": self.date.isoformat(),
            "from_account": self.from_account,
            "to_account": self.to_account,
            "amount": money(self.amount),
            "description": self.description,
        }


@dataclass(frozen=True)
class HistoricalEntry:
    id: str
    date: date
    description: str
    lines: tuple[JournalLine, ...]
    status = "posted"

    def get_journal_lines(self) -> tuple[JournalLine, ...]:
        # Historical entry → original journal lines in file order.
        # Example: JE-016 in the sample ledger → lines for 1100, 4900 and 4000 in that order.
        return self.lines

    def as_dict(self) -> dict:
        # Historical entry → history row with a From/To pair or a full compound breakdown.
        # Example: Sample JE-016 → amount="15000.00", three lines and both account fields set to None.
        result = {
            "id": self.id,
            "date": self.date.isoformat(),
            "description": self.description,
            "status": self.status,
            "amount": money(sum(line.debit for line in self.lines)),
            "from_account": None,
            "to_account": None,
        }
        if len(self.lines) == 2:
            for line in self.lines:
                side = "from_account" if line.credit else "to_account"
                result[side] = line.account
        else:
            # A compound entry has no single From/To pair.
            result["lines"] = [line.as_dict() for line in self.lines]
        return result
