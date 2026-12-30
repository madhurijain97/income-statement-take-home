"""Replay a historical file in memory before replacing the live ledger."""
import json
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from .account import Account, AccountType, Subtype
from .errors import LedgerError
from .transaction import HistoricalEntry, JournalLine, parse_amount

logger = logging.getLogger(__name__)

ALLOWED_SUBTYPES = {
    AccountType.ASSET: {Subtype.BALANCE_SHEET},
    AccountType.LIABILITY: {Subtype.BALANCE_SHEET},
    AccountType.EQUITY: {Subtype.BALANCE_SHEET},
    AccountType.REVENUE: {
        Subtype.OPERATING_REVENUE, Subtype.CONTRA_REVENUE, Subtype.OTHER_INCOME,
    },
    AccountType.EXPENSE: {Subtype.COGS, Subtype.OPERATING_EXPENSE},
}


@dataclass(frozen=True)
class Rejection:
    index: int
    id: str
    code: str
    message: str


@dataclass(frozen=True)
class ImportSummary:
    accounts_loaded: int
    entries_received: int
    entries_posted: int
    drafts_skipped: int
    voids_skipped: int
    entries_rejected: int
    errors: tuple[Rejection, ...]


@dataclass
class ImportResult:
    company: str
    accounts: dict[str, Account]
    entries: tuple[HistoricalEntry, ...]
    reserved_ids: frozenset[str]
    summary: ImportSummary


def _text(value) -> str:
    # Raw JSON value → trimmed text, or an empty string for non-text values.
    # Example: _text("  Cash ") → "Cash".
    return value.strip() if isinstance(value, str) else ""


def _read_file(raw: bytes):
    # Uploaded bytes → decoded ledger with validated top-level fields.
    # Example: _read_file(b'{}') → INVALID_IMPORT because the required fields are missing.
    try:
        data = json.loads(raw.decode("utf-8-sig"))
        # Reject invalid Unicode escapes before they reach a response.
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError):
        raise LedgerError("INVALID_IMPORT", "Choose a valid UTF-8 JSON file.", 400) from None

    if (
        not isinstance(data, dict)
        or not _text(data.get("company"))
        or data.get("currency") != "USD"
        or not isinstance(data.get("journal_entries"), list)
        or not isinstance(data.get("accounts"), list)
        or not data["accounts"]
    ):
        raise LedgerError(
            "INVALID_IMPORT", "Expected a company, USD, accounts and journal_entries.", 400
        )
    return data


def _parse_accounts(items: list) -> dict[str, Account]:
    # Account records → unique accounts keyed by number, each with its opening balance.
    # Example: Two Cash records numbered "1000" → INVALID_IMPORT for the duplicate number.
    accounts = {}
    for index, item in enumerate(items):
        try:
            number = _text(item["number"])
            name = _text(item["name"])
            kind = AccountType(item["type"])
            subtype = Subtype(item["subtype"])
            active = item["is_active"]

            if not number or not name or number in accounts:
                raise ValueError
            if not isinstance(active, bool) or subtype not in ALLOWED_SUBTYPES[kind]:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise LedgerError(
                "INVALID_IMPORT", f"Invalid or duplicate account at index {index}.", 400
            ) from None

        accounts[number] = Account(number, name, kind, subtype, active)
    return accounts


def _parse_line(item: dict) -> JournalLine:
    # Raw line → a journal line with exactly one positive side, in cents.
    # Example: {"account": "6100", "debit": "2.50", "credit": "0"} → JournalLine("6100", 250, 0).
    if not isinstance(item, dict) or not all(
        isinstance(item.get(key), str) for key in ("account", "debit", "credit")
    ):
        raise LedgerError("INVALID_LINE", "Each line needs account, debit and credit strings.")
    debit = parse_amount(item["debit"], allow_zero=True)
    credit = parse_amount(item["credit"], allow_zero=True)
    if (debit == 0 and credit == 0) or (debit > 0 and credit > 0):
        raise LedgerError("INVALID_LINE", "Exactly one side must be positive.")
    return JournalLine(item["account"].strip(), debit, credit)


def _parse_entry(item: dict, entry_id: str, today: date) -> HistoricalEntry:
    # Posted record, ID and current date → a dated, balanced historical entry.
    # Example: JE-1 dated 2026-04-01 with today set to 2026-03-31 → INVALID_DATE.
    try:
        day = date.fromisoformat(item.get("date"))
        if day.isoformat() != item["date"] or day > today:
            raise ValueError
    except (TypeError, ValueError):
        raise LedgerError("INVALID_DATE", "Expected a non-future YYYY-MM-DD date.") from None
    memo = item.get("memo", "")
    if not isinstance(memo, str) or not isinstance(item.get("lines"), list):
        raise LedgerError("INVALID_ENTRY", "Expected a line array and optional text memo.")
    lines = tuple(_parse_line(line) for line in item["lines"])
    if len({line.account for line in lines}) < 2:
        raise LedgerError("INVALID_ENTRY", "At least two distinct accounts are required.")
    if sum(line.net_debit for line in lines) != 0:
        raise LedgerError("UNBALANCED", "Total debits and credits must match.")
    return HistoricalEntry(entry_id, day, memo, lines)


def _apply_entry(accounts: dict[str, Account], entry: HistoricalEntry):
    # Account map and entry → all affected balances updated together, or none on failure.
    # Example: $2.50 Cash credit and Rent debit → Cash falls 250 cents and Rent rises 250 cents.
    # Combine repeated lines first. Historical entries can predate account deactivation.
    changes = defaultdict(int)
    for line in entry.lines:
        if line.account not in accounts:
            raise LedgerError("ACCOUNT_NOT_FOUND", "Unknown account in journal entry.")
        changes[line.account] += line.net_debit
    replacements = {
        number: accounts[number].apply_net_debit(delta)
        for number, delta in changes.items()
    }
    accounts.update(replacements)


def load_history(raw: bytes, today: date) -> ImportResult:
    # File bytes and current date → replayed accounts, posted entries, reserved IDs and import summary.
    # Example: Two valid postings and one draft dated yesterday → 2 accepted entries and 1 skipped draft.
    data = _read_file(raw)
    accounts = _parse_accounts(data["accounts"])
    records = data["journal_entries"]
    reserved_ids = set()
    pending = []
    accepted = []
    errors = []
    drafts = voids = 0

    def reject(index, entry_id, exc):
        # Source index, entry ID and error → a log message and a rejection in the import summary.
        # Example: Index 3, JE-4, INVALID_DATE → log warning and add JE-4 to the rejection list.
        logger.warning("Historical entry at index %d rejected: %s", index, exc.code)
        errors.append(Rejection(index, entry_id, exc.code, str(exc)))

    # Reserve IDs in file order, including skipped or rejected entries.
    for index, record in enumerate(records):
        entry_id = _text(record.get("id")) if isinstance(record, dict) else ""
        try:
            if not entry_id or entry_id in reserved_ids:
                raise LedgerError("INVALID_ID", "Missing or duplicate entry ID.")
            reserved_ids.add(entry_id)
            status = record.get("status")
            if status == "draft":
                drafts += 1
            elif status == "void":
                voids += 1
            elif status == "posted":
                entry = _parse_entry(record, entry_id, today)
                pending.append((index, entry))
            else:
                raise LedgerError("INVALID_STATUS", "Unknown journal status.")
        except LedgerError as exc:
            reject(index, entry_id, exc)

    # Python's stable sort retains original order on a date with multiple postings.
    for index, entry in sorted(pending, key=lambda pair: pair[1].date):
        try:
            _apply_entry(accounts, entry)
            accepted.append(entry)
        except LedgerError as exc:
            reject(index, entry.id, exc)

    if not accepted:
        reason = errors[0].message if errors else "No posted entries found."
        raise LedgerError("NO_VALID_POSTINGS", f"No entries imported. {reason}")

    summary = ImportSummary(
        accounts_loaded=len(accounts),
        entries_received=len(records),
        entries_posted=len(accepted),
        drafts_skipped=drafts,
        voids_skipped=voids,
        entries_rejected=len(errors),
        errors=tuple(sorted(errors, key=lambda error: error.index)),
    )
    return ImportResult(
        company=data["company"].strip(),
        accounts=accounts,
        entries=tuple(accepted),
        reserved_ids=frozenset(reserved_ids),
        summary=summary,
    )
