from collections import defaultdict
from datetime import date

from .account import AccountType, Subtype
from .errors import LedgerError
from .transaction import money
from .transaction_service import Ledger


SECTIONS = {
    Subtype.OPERATING_REVENUE: "revenue",
    Subtype.CONTRA_REVENUE: "revenue",
    Subtype.COGS: "cost_of_goods_sold",
    Subtype.OPERATING_EXPENSE: "operating_expenses",
    Subtype.OTHER_INCOME: "other_income",
}


class ProfitAndLoss:
    def __init__(self, start: str, end: str, today: date):
        # Start, end and current date → validated inclusive reporting period.
        # Example: "2026-03-31" through "2026-03-01" as of March 31 → INVALID_DATE_RANGE.
        try:
            self.start, self.end = date.fromisoformat(start), date.fromisoformat(end)
        except ValueError:
            raise LedgerError("INVALID_DATE_RANGE", "Use valid YYYY-MM-DD dates.", 400) from None
        if (
            start != self.start.isoformat()
            or end != self.end.isoformat()
            or not self.start <= self.end <= today
        ):
            raise LedgerError(
                "INVALID_DATE_RANGE", "Use YYYY-MM-DD dates with start ≤ end ≤ today.", 400
            )

    def _activity(self, ledger: Ledger) -> dict[str, int]:
        # Ledger and reporting period → net revenue and expense activity in cents per account.
        # Example: One $2.50 rent payment in the period → {"6100": 250}.
        # Use all posted lines, even when an account is now inactive.
        amounts = defaultdict(int)
        for entry in ledger.transactions:
            if not self.start <= entry.date <= self.end:
                continue
            for line in entry.get_journal_lines():
                account = ledger.accounts[line.account]
                if account.type in (AccountType.REVENUE, AccountType.EXPENSE):
                    amounts[line.account] += account.balance_change(line.net_debit)
        return amounts

    def generate(self, ledger: Ledger) -> dict:
        # Ledger and reporting period → income statement with USD amounts formatted for the API.
        # Example: $10.00 in sales and $2.50 in rent → net_income="7.50".
        # Include each section even when it has no activity.
        rows = {section: [] for section in SECTIONS.values()}
        totals = dict.fromkeys(rows, 0)
        for number, cents in sorted(self._activity(ledger).items()):
            account = ledger.accounts[number]
            section = SECTIONS[account.subtype]
            rows[section].append({
                "account_number": number, "name": account.name, "amount": money(cents)
            })
            totals[section] += cents

        gross_profit = totals["revenue"] - totals["cost_of_goods_sold"]
        operating_income = gross_profit - totals["operating_expenses"]
        result: dict = {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "gross_profit": money(gross_profit),
            "operating_income": money(operating_income),
            "net_income": money(operating_income + totals["other_income"]),
        }
        for section, accounts in rows.items():
            result[section] = {"accounts": accounts, "total": money(totals[section])}
        return result
