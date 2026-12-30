from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest

from backend import historical_loader
from backend.main import create_app


def test_import_counts_and_active_accounts(client, imported_ledger, post):
    # Example: Sample upload → 22 posted entries and 14 active accounts.
    assert imported_ledger == {
        "accounts_loaded": 15,
        "entries_received": 25,
        "entries_posted": 22,
        "drafts_skipped": 1,
        "voids_skipped": 2,
        "entries_rejected": 0,
        "errors": [],
    }
    meta = client.get("/accounts").json()
    assert meta["last_import"] == imported_ledger
    assert not meta["can_import"]
    assert len(meta["accounts"]) == 14
    assert all(a["number"] != "6300" and "balance" not in a for a in meta["accounts"])
    assert post("1000", "6300").json()["error"] == "INACTIVE_ACCOUNT"


def test_posted_entries_and_balances(client, imported_ledger):
    # Example: Sample upload → ending Cash balance $47,992.93.
    ledger = client.app.state.service.snapshot
    assert ledger.accounts["1000"].balance == 4_799_293
    assert ledger.accounts["1200"].balance == 8_572_725
    assert ledger.accounts["6300"].balance == 10_250_010
    assert len(ledger.transactions) == 22
    ids = {e.id for e in ledger.transactions}
    assert ids == {f"JE-{n:03d}" for n in range(1, 26) if n not in (9, 19, 25)}
    start = date(2026, 1, 1)
    end = date(2026, 3, 31)
    assert sum(start <= entry.date <= end for entry in ledger.transactions) == 20


def test_imported_history_hides_inactive_entries_and_keeps_compound_lines(client, imported_ledger):
    # Example: 22 postings including inactive JE-008 → 21 visible rows with JE-016 expanded into three lines.
    rows = client.get("/transactions").json()["transactions"]
    assert len(rows) == 21
    assert "JE-008" not in {row["id"] for row in rows}
    compound, = [r for r in rows if r["id"] == "JE-016"]
    assert compound["from_account"] is compound["to_account"] is None
    assert compound["amount"] == "15000.00"
    assert [line["account"] for line in compound["lines"]] == ["1100", "4900", "4000"]


@pytest.mark.parametrize(
    "problem", ["duplicate", "unknown", "incompatible", "nonbool", "currency", "empty"]
)
def test_invalid_chart_does_not_lock_import(client, ledger_data, problem):
    # Example: Invalid account chart → HTTP 400 with import still available.
    accounts = ledger_data["accounts"]
    if problem == "duplicate":
        accounts.append(accounts[0])
    elif problem == "unknown":
        accounts[0]["type"] = "other"
    elif problem == "incompatible":
        accounts[0]["subtype"] = "cogs"
    elif problem == "nonbool":
        accounts[0]["is_active"] = "false"
    elif problem == "currency":
        ledger_data["currency"] = "EUR"
    else:
        ledger_data["accounts"] = []
    before = client.app.state.service.snapshot
    response = client.post("/import", json=ledger_data)
    assert response.status_code == 400
    assert response.json()["error"] == "INVALID_IMPORT"
    assert client.app.state.service.snapshot is before and before.can_import


def test_retry_then_partial_success_and_collision(client, ledger_data, post, report):
    # Example: Reserved TXN-000001 in import → next manual ID is TXN-000002.
    assert post(amount="-1").status_code == 400
    assert client.post("/import", content=b"{").status_code == 400
    entry = ledger_data["journal_entries"][0]
    ledger_data["journal_entries"] = []
    assert client.post("/import", json=ledger_data).status_code == 422
    ledger_data["accounts"][0]["number"] = "0007"
    ledger_data["journal_entries"] = [dict(entry, id="TXN-000001"), dict(entry, lines=[])]
    summary = client.post("/import", json=ledger_data).json()
    assert summary["entries_posted"] == summary["entries_rejected"] == 1
    assert summary["errors"][0]["index"] == 1
    assert client.post("/import", json=ledger_data).status_code == 409
    assert post("1000", "6100").status_code == 404
    result = post("0007", "6100", "1.23")
    assert result.status_code == 201
    assert result.json()["id"] == "TXN-000002"
    assert report()["net_income"] == "-1.23"
    assert client.get("/accounts").json()["last_import"] == summary
    assert create_app().state.service.snapshot.can_import


def test_manual_post_blocks_import(client, post, ledger_data):
    # Example: Successful $1 manual post followed by import → HTTP 409 and one entry retained.
    assert post().status_code == 201
    assert not client.get("/accounts").json()["can_import"]
    assert client.post("/import", json=ledger_data).status_code == 409
    assert len(client.app.state.service.snapshot.transactions) == 1


def test_unexpected_failure_keeps_original_snapshot(client, ledger_data, monkeypatch):
    # Example: Failure during JE-002 → HTTP 500 and original ledger unchanged.
    original = historical_loader._apply_entry

    def crash(accounts, entry):
        # Example: Apply JE-002 to temporary accounts → raise RuntimeError("interrupted").
        original(accounts, entry)
        if entry.id == "JE-002":
            raise RuntimeError("interrupted")

    monkeypatch.setattr(historical_loader, "_apply_entry", crash)
    before = client.app.state.service.snapshot
    assert client.post("/import", json=ledger_data).status_code == 500
    assert client.app.state.service.snapshot is before and before.can_import


@pytest.mark.parametrize("both_import", [True, False])
def test_competing_writes(client, ledger_data, post, both_import):
    # Example: Two concurrent imports → one HTTP 200 and one HTTP 409.
    ledger_data["journal_entries"] = ledger_data["journal_entries"][:1]

    def upload():
        # Example: One-entry upload to a fresh session → HTTP 200.
        return client.post("/import", json=ledger_data)

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(upload), pool.submit(upload if both_import else post)]
        codes = [r.result().status_code for r in requests]
    state = client.app.state.service.snapshot
    if both_import:
        assert sorted(codes) == [200, 409]
        assert len(state.transactions) == 1
    else:
        assert codes in ([200, 201], [409, 201])
        assert len(state.transactions) == (2 if codes[0] == 200 else 1)
