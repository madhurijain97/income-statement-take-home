from datetime import date

import pytest


def test_transaction_contract_and_history(client, post, clock):
    # Example: Two rent posts and a later transfer → transfer first in the three-entry history.
    assert client.get("/transactions").json() == {"transactions": []}
    response = post(description="Rent")
    assert response.status_code == 201
    first = response.json()
    assert first["id"]
    assert first == {
        "id": first["id"], "date": "2026-03-31", "from_account": "1000",
        "to_account": "6100", "amount": "1.00", "description": "Rent",
    }
    second = post(description="Rent").json()
    assert second["id"] != first["id"]
    clock.today = date(2026, 4, 1)
    third = post("1000", "1100").json()
    assert third["description"] == ""
    assert third["date"] == "2026-04-01"
    for _ in range(2):
        history = client.get("/transactions")
        assert history.status_code == 200
        assert history.json() == {"transactions": [third, second, first]}


@pytest.mark.parametrize("value,expected", [
    ("1", "1.00"), ("1.2", "1.20"), ("1.20", "1.20"), ("0.01", "0.01")
])
def test_money_format(post, value, expected):
    # Example: "1.2" → "1.20" in the response.
    assert post(amount=value).json()["amount"] == expected


@pytest.mark.parametrize("value", [
    None, 1, True, "", " ", "abc", "0", "0.00", "-1", "10.999", "10.000",
    "1e3", "+1", "1,000", "NaN", "2."
])
def test_bad_amount(post, value):
    # Example: "10.999" → HTTP 400 with INVALID_INPUT.
    assert_error(post(amount=value), 400, "INVALID_INPUT")


def assert_error(response, status, code):
    # Example: HTTP 422 with SAME_ACCOUNT and matching expectations → assertions pass.
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"error", "message"}
    assert body["error"] == code
    assert body["message"]


def test_bad_body(client, post):
    # Example: Client-supplied transaction ID → HTTP 400 and no posting.
    valid = {"from_account": "1000", "to_account": "6100", "amount": "1"}
    for key in valid:
        body = valid.copy()
        del body[key]
        assert_error(client.post("/transactions", json=body), 400, "INVALID_INPUT")
    malformed = client.post("/transactions", content="{", headers={"Content-Type": "application/json"})
    assert_error(malformed, 400, "INVALID_INPUT")
    for extra in ({"date": "2026-03-31"}, {"id": "x"}, {"balance": 2}):
        assert_error(post(**extra), 400, "INVALID_INPUT")
    assert_error(post("1000", "1000"), 422, "SAME_ACCOUNT")
    assert client.get("/transactions").json()["transactions"] == []


@pytest.mark.parametrize("number,status,code", [
    (" ", 400, "INVALID_INPUT"), (None, 400, "INVALID_INPUT"),
    ("6300", 422, "INACTIVE_ACCOUNT"), ("9999", 404, "ACCOUNT_NOT_FOUND")
])
def test_invalid_account_either_side(client, post, number, status, code):
    # Example: Account 9999 on either side → HTTP 404 and no balance change.
    before = client.app.state.service.snapshot
    assert_error(post(source=number), status, code)
    assert_error(post(target=number), status, code)
    assert client.app.state.service.snapshot is before


@pytest.mark.parametrize("query", [
    "", "start=2026-03-01", "end=2026-03-01",
    "start=20260301&end=2026-03-31", "start=2026-02-30&end=2026-03-31",
    "start=2026-03-02&end=2026-03-01", "start=2026-03-31&end=2026-04-01",
    "start=2026-04-01&end=2026-04-02",
])
def test_invalid_range(client, query):
    # Example: Start date without an end date → HTTP 400 with INVALID_DATE_RANGE.
    assert_error(client.get("/income-statement?" + query), 400, "INVALID_DATE_RANGE")


def test_unexpected_failure(client, post, monkeypatch):
    # Example: Posting raises a private exception → generic HTTP 500 response.
    service = client.app.state.service
    before = service.snapshot

    def fail(*args, **kwargs):
        # Example: Any posting arguments → raise RuntimeError("private diagnostic").
        raise RuntimeError("private diagnostic")

    monkeypatch.setattr(service, "process_transaction", fail)
    response = post(description="private memo")
    assert_error(response, 500, "INTERNAL_ERROR")
    assert "private" not in response.text
    assert service.snapshot is before


def test_read_endpoints_do_not_cache(client):
    # Example: GET /transactions → Cache-Control header set to no-store.
    for path in ("/accounts", "/transactions", "/income-statement?start=2026-03-01&end=2026-03-31"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"


def test_frontend_served_by_same_app(client):
    # Example: GET / → HTTP 200 with the journal page.
    page = client.get("/")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    for path in ("/static/styles.css", "/static/app.js"):
        assert client.get(path).status_code == 200
    assert client.get("/static/../backend/main.py").status_code == 404


def test_transaction_logs_include_submitted_fields(post, caplog):
    # Example: Post $12.50 with a multiline memo → submitted fields logged on one line.
    caplog.set_level("INFO", logger="uvicorn.error.daybook")
    assert post(amount="12.50", description="Office\nrent").status_code == 201
    assert 'POST /transactions fields={"from_account": "1000", "to_account": "6100",' in caplog.text
    assert '"amount": "12.50"' in caplog.text
    assert '"description": "Office\\nrent"' in caplog.text

    caplog.clear()
    assert post(amount="100001").status_code == 422
    assert '"amount": "100001"' in caplog.text
    assert "INSUFFICIENT_BALANCE" in caplog.text

    caplog.clear()
    assert post(amount="9.99", token="private-value").status_code == 400
    assert '"amount": "9.99"' in caplog.text
    assert "private-value" not in caplog.text


def test_import_logs_counts_only(client, ledger_data, caplog):
    # Example: Upload the sample ledger → log import counts without the raw file.
    caplog.set_level("INFO", logger="uvicorn.error.daybook")
    ledger_data["journal_entries"] = ledger_data["journal_entries"][:1]
    ledger_data["journal_entries"][0]["memo"] = "private memo"
    assert client.post("/import", json=ledger_data).status_code == 200
    assert "POST /import accounts=15 received=1 posted=1 drafts=0 voids=0 rejected=0" in caplog.text
    assert "private memo" not in caplog.text
