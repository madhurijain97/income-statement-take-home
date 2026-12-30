import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


@pytest.fixture
def clock():
    # Example: Fresh test → clock.today is 2026-03-31.
    return SimpleNamespace(today=date(2026, 3, 31))


@pytest.fixture
def client(clock):
    # Example: March 31 clock → isolated test client that posts on March 31.
    with TestClient(create_app(lambda: clock.today), raise_server_exceptions=False) as http:
        yield http


@pytest.fixture
def post(client):
    # Example: Test client → post helper with a default $1 rent payment.
    def submit(source="1000", target="6100", amount="1.00", **extra):
        # Example: submit(amount="2.50") → HTTP 201 for a $2.50 rent payment.
        body = {
            "from_account": source,
            "to_account": target,
            "amount": amount,
            **extra,
        }
        return client.post("/transactions", json=body)

    return submit


@pytest.fixture
def report(client):
    # Example: Test client → report helper that defaults to March 2026.
    def get(start="2026-03-01", end="2026-03-31"):
        # Example: get() on an empty ledger → March statement with net_income="0.00".
        response = client.get("/income-statement", params={"start": start, "end": end})
        assert response.status_code == 200, response.text
        return response.json()

    return get


@pytest.fixture
def ledger_file():
    # Example: Default fixture → path to historical_data/ledger.json.
    return Path(__file__).resolve().parents[1] / "historical_data" / "ledger.json"


@pytest.fixture
def ledger_data(ledger_file):
    # Example: Sample file → dictionary with 25 journal entries.
    return json.loads(ledger_file.read_text(encoding="utf-8"))


@pytest.fixture
def imported_ledger(client, clock, ledger_file):
    # Example: Sample file as of April 2, 2026 → summary with 22 postings.
    # Include the April posting so the Q1 tests also check the upper date bound.
    clock.today = date(2026, 4, 2)
    response = client.post(
        "/import", content=ledger_file.read_bytes(), headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 200, response.text
    return response.json()
