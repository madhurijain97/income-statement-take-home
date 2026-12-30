from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from backend.main import create_app


def test_posting_commits_both_lines_and_preserves_snapshot(client, post):
    # Example: $1.25 rent payment → new Cash balance $99,998.75, previous snapshot unchanged.
    service = client.app.state.service
    before = service.snapshot
    assert post(amount="1.25").status_code == 201
    after = service.snapshot
    assert before.accounts["1000"].balance == 10_000_000
    assert after.accounts["1000"].balance == 9_999_875
    assert after.accounts["6100"].balance == 10_000_125
    entry, = after.transactions
    assert [(line.account, line.debit, line.credit) for line in entry.get_journal_lines()] == [
        ("1000", 0, 125), ("6100", 125, 0)
    ]


@pytest.mark.parametrize("source,target", [("1000", "6100"), ("4000", "2000")])
def test_overdraft_on_either_side_is_atomic(client, post, report, source, target, caplog):
    # Example: Reduce a $100,000 balance by $100,000.01 → HTTP 422 and neither account changes.
    service = client.app.state.service
    before = service.snapshot
    statement = report()
    response = post(source, target, "100000.01")
    assert response.status_code == 422
    assert response.json()["error"] == "INSUFFICIENT_BALANCE"
    assert "INSUFFICIENT_BALANCE" in caplog.text
    assert service.snapshot is before
    assert report() == statement
    assert post(source, target, "100000").status_code == 201
    assert post(source, target, "0.01").status_code == 422


def test_cumulative_limit_and_recovery(client, post):
    # Example: Pay $60,000, try $45,000, then pay $40,000 → middle payment rejected, Cash ends at $0.
    assert post(amount="60000").status_code == 201
    assert post(amount="45000").status_code == 422
    assert post(amount="40000").status_code == 201
    assert client.app.state.service.snapshot.accounts["1000"].balance == 0


def test_competing_submissions(client, post):
    # Example: Two simultaneous $75,000 payments → one succeeds and $25,000 remains.
    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(post, amount="75000") for _ in range(2)]
        results = [request.result().status_code for request in requests]
    assert sorted(results) == [201, 422]
    state = client.app.state.service.snapshot
    assert len(state.transactions) == 1
    assert state.accounts["1000"].balance == 2_500_000


def test_fresh_instance_and_inactive_visibility(client, post):
    # Example: New service after a posting → 15 fresh accounts and an empty journal.
    assert post().status_code == 201
    service = client.app.state.service
    fresh = create_app().state.service.snapshot
    assert len(fresh.accounts) == 15
    assert all(a.balance == 10_000_000 for a in fresh.accounts.values())
    assert not fresh.transactions
    assert len(service.snapshot.transactions) == 1
    accounts = dict(service.snapshot.accounts)
    accounts["6100"] = replace(accounts["6100"], is_active=False)
    inactive_ledger = replace(service.snapshot, accounts=accounts)
    assert not inactive_ledger.visible_transactions()


# Representative credit account, debit account and expected credit sign.
# Use different accounts within a type when the chart permits it.
ACCOUNT_CASES = {
    "asset": ("1000", "1100", -1),
    "liability": ("2000", "2100", 1),
    "equity": ("3000", "3000", 1),
    "revenue": ("4000", "4100", 1),
    "expense": ("6000", "6100", -1),
}


@pytest.mark.parametrize("source_type,target_type", [
    (source, target)
    for source in ACCOUNT_CASES
    for target in ACCOUNT_CASES
    if (source, target) != ("equity", "equity")  # Only one equity account.
])
def test_account_type_pair(client, post, source_type, target_type):
    # Example: Credit Cash and debit Rent by $1.23 → Cash falls and Rent rises by 123 cents.
    source, _, credit_sign = ACCOUNT_CASES[source_type]
    _, target, target_credit_sign = ACCOUNT_CASES[target_type]
    service = client.app.state.service
    expected = {key: a.balance for key, a in service.snapshot.accounts.items()}
    expected[source] += credit_sign * 123
    expected[target] -= target_credit_sign * 123

    response = post(source, target, "1.23")

    assert response.status_code == 201, response.text
    assert {key: a.balance for key, a in service.snapshot.accounts.items()} == expected
    assert len(service.snapshot.transactions) == 1
