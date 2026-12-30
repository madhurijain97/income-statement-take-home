import asyncio
from dataclasses import dataclass, replace
from datetime import date
from types import MappingProxyType
from typing import Callable, Mapping, Optional, Union

from .account import Account, initial_accounts
from .errors import LedgerError
from .historical_loader import ImportSummary, load_history
from .transaction import HistoricalEntry, Transaction


PostedEntry = Union[Transaction, HistoricalEntry]


@dataclass(frozen=True)
class Ledger:
    accounts: Mapping[str, Account]
    transactions: tuple[PostedEntry, ...] = ()
    company: str = ""
    summary: Optional[ImportSummary] = None
    reserved_ids: frozenset[str] = frozenset()
    next_sequence: int = 1

    @property
    def can_import(self) -> bool:
        # Ledger state → true only before the first successful import or manual posting.
        # Example: One successful manual posting → can_import is False.
        return self.summary is None and not self.transactions

    def visible_transactions(self) -> list[PostedEntry]:
        # Posted entries → newest-first history excluding entries that use inactive accounts.
        # Example: Sample ledger with 22 posted entries → 21 visible entries, excluding JE-008.
        # Stable sort preserves reverse insertion order on each date.
        visible = [
            entry for entry in reversed(self.transactions)
            if all(self.accounts[line.account].is_active for line in entry.get_journal_lines())
        ]
        return sorted(visible, key=lambda entry: entry.date, reverse=True)


class TransactionService:
    def __init__(self, today: Callable[[], date]):
        # Date provider → a new session with default accounts, an empty journal and a write lock.
        # Example: TransactionService(date.today) → fresh ledger with 15 accounts and no transactions.
        self.today = today
        self.snapshot = Ledger(MappingProxyType(initial_accounts()))
        self._lock = asyncio.Lock()

    async def import_history(self, raw: bytes) -> ImportSummary:
        # Uploaded bytes → one committed ledger and its import summary, or an unchanged session on failure.
        # Example: A second import after a successful upload → IMPORT_LOCKED (HTTP 409).
        async with self._lock:
            if not self.snapshot.can_import:
                raise LedgerError("IMPORT_LOCKED", "This session already has journal entries.", 409)
            result = load_history(raw, self.today())
            self.snapshot = Ledger(
                accounts=MappingProxyType(result.accounts),
                transactions=result.entries,
                company=result.company,
                summary=result.summary,
                reserved_ids=result.reserved_ids,
            )
            return result.summary

    async def create_transaction(self, source: str, target: str, cents: int, description: str):
        # Account numbers, cents and description → committed posting and its API response.
        # Example: First call with ("1000", "6100", 250, "Rent") → id="TXN-000001", amount="2.50".
        async with self._lock:
            current = self.snapshot
            # The uploaded file may already use IDs in our TXN sequence.
            sequence = current.next_sequence
            while f"TXN-{sequence:06d}" in current.reserved_ids:
                sequence += 1
            transaction = Transaction(
                f"TXN-{sequence:06d}",
                self.today(), source, target, cents, description,
            )
            updated = self.process_transaction(current, transaction)
            response = transaction.as_dict()
            # Readers hold immutable snapshots. Only publish a complete update.
            self.snapshot = replace(updated, next_sequence=sequence + 1)
            return response

    @staticmethod
    def process_transaction(current: Ledger, transaction: Transaction) -> Ledger:
        # Current ledger and manual transaction → a new snapshot with both balances and the journal updated.
        # Example: Fresh ledger and $2.50 rent payment → Cash $99,997.50, Rent $100,002.50 and one entry.
        source = transaction.from_account
        target = transaction.to_account
        if source not in current.accounts or target not in current.accounts:
            raise LedgerError("ACCOUNT_NOT_FOUND", "Unknown account number.", 404)

        # Stage both sides privately. If either fails, the original ledger stays intact.
        accounts = dict(current.accounts)
        accounts[source] = accounts[source].credit(transaction.amount)
        accounts[target] = accounts[target].debit(transaction.amount)
        return replace(
            current,
            accounts=MappingProxyType(accounts),
            transactions=current.transactions + (transaction,),
        )
