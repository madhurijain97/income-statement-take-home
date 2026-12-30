import json
from datetime import date

import pytest

from backend.errors import LedgerError
from backend.historical_loader import load_history


def line(account, debit="0.00", credit="0.00"):
    # Example: line("1000", "1") → {"account": "1000", "debit": "1", "credit": "0.00"}.
    return {"account": account, "debit": debit, "credit": credit}


def entry(name, day, *lines):
    # Example: entry("A", "02", *lines) → posted record A dated 2026-01-02.
    return {"id": name, "status": "posted", "date": "2026-01-" + day, "lines": lines}


def replay(data, *entries):
    # Example: Sample accounts plus one valid January entry → import result with one posting.
    data["journal_entries"] = entries
    return load_history(json.dumps(data).encode(), date(2026, 5, 1))


def test_sort_before_replay_and_keep_tie_order(ledger_data):
    # Example: B and C dated Jan 2, A dated Jan 1, file order B/A/C → replay order A/B/C.
    withdrawal = (line("1000", credit="100001"), line("6100", "100001"))
    deposit = (line("1000", "1"), line("4000", credit="1"))
    result = replay(
        ledger_data,
        entry("B", "02", *withdrawal),
        entry("A", "01", *deposit),
        entry("C", "02", *deposit),
    )
    assert [e.id for e in result.entries] == ["A", "B", "C"]
    assert result.accounts["1000"].balance == 100
    result = replay(ledger_data, entry("A", "01", *withdrawal), entry("B", "01", *deposit))
    assert [e.id for e in result.entries] == ["B"]
    assert result.summary.errors[0].code == "INSUFFICIENT_BALANCE"


def test_repeated_account_uses_net_change(ledger_data):
    # Example: Cash credit $100,001 and debit $1 in one entry → ending Cash balance $0.
    compound = entry(
        "one", "01",
        line("1000", credit="100001"),
        line("1000", debit="1"),
        line("6100", debit="100000"),
    )
    result = replay(ledger_data, compound)
    assert result.accounts["1000"].balance == 0
    assert len(result.entries[0].lines) == 3


@pytest.mark.parametrize("bad_lines", [
    [], [line("1000", "1")],
    [line("1000", "1"), line("1000", credit="1")],
    [line("1000", "1"), line("9999", credit="1")],
    [line("1000", "1"), line("6100", credit="2")],
    [line("1000", "1", "1"), line("6100")],
    [line("1000"), line("6100", "1"), line("4000", credit="1")],
    [line("1000", "1.000"), line("6100", credit="1")],
    [line("1000", 1), line("6100", credit="1")],
    [line("1000", "-1"), line("6100", credit="1")],
    [line("6100", "100000"), line("1100", "0.01"), line("1000", credit="100000.01")],
])
def test_skip_whole_bad_entry_and_continue(ledger_data, bad_lines):
    # Example: Bad entry followed by a $1 rent payment → one rejection and only the rent posted.
    valid = entry("good", "02", line("1000", credit="1"), line("6100", "1"))
    result = replay(ledger_data, entry("bad", "01", *bad_lines), valid)
    assert [e.id for e in result.entries] == ["good"]
    assert result.summary.entries_rejected == 1
    assert result.summary.errors[0].id == "bad"
    assert result.accounts["6100"].balance == 10_000_100
    assert result.accounts["1100"].balance == 10_000_000
    assert result.accounts["1000"].balance == 9_999_900


def test_diagnostics_and_duplicate_ids_in_source_order(ledger_data):
    # Example: Repeated ID "same" → INVALID_ID, while identical content with a new ID posts.
    first = entry("same", "03", line("1000", "1"), line("4000", credit="1"))
    result = replay(
        ledger_data,
        first,
        dict(first, date="2026-01-01"),
        dict(first, id="dup-content"),
        dict(first, id="bad", status="pending"),
        dict(first, id="future", date="2027-01-01"),
        dict(first, id="invalid", date="2026-02-30"),
        None,
    )
    assert [e.id for e in result.entries] == ["same", "dup-content"]
    assert [e.code for e in result.summary.errors] == [
        "INVALID_ID", "INVALID_STATUS", "INVALID_DATE", "INVALID_DATE", "INVALID_ID"
    ]


@pytest.mark.parametrize("raw", [b"[]", b"{", b"\xff", b"{}", b"null"])
def test_unreadable_or_missing_data(raw):
    # Example: Truncated JSON b"{" → INVALID_IMPORT.
    with pytest.raises(LedgerError) as error:
        load_history(raw, date.today())
    assert error.value.code == "INVALID_IMPORT"
