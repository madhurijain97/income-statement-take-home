from datetime import date
from decimal import Decimal

import pytest


def test_empty_statement(report):
    # Example: Empty March ledger → all totals are "0.00".
    empty = {"accounts": [], "total": "0.00"}
    assert report() == {
        "start": "2026-03-01", "end": "2026-03-31",
        "revenue": empty, "cost_of_goods_sold": empty, "gross_profit": "0.00",
        "operating_expenses": empty, "operating_income": "0.00",
        "other_income": empty, "net_income": "0.00",
    }


def test_inclusive_period(clock, post, report):
    # Example: March 29–30 inclusive → net income $6.00.
    for day, amount in enumerate(("1", "2", "4", "8"), start=28):
        clock.today = date(2026, 3, day)
        assert post("4000", "1000", amount).status_code == 201
    assert report("2026-03-29", "2026-03-30")["net_income"] == "6.00"
    assert report("2026-03-30", "2026-03-30")["net_income"] == "4.00"
    assert report("2026-03-27", "2026-03-27")["net_income"] == "0.00"


def test_precision_and_net_zero_activity(post, report):
    # Example: $100 rent less a $99.99 refund → net income -$0.01.
    for amount in ("0.10", "0.20"):
        post(amount=amount)
    assert report()["net_income"] == "-0.30"
    for _ in range(100):
        post(amount="0.01")
    assert report()["net_income"] == "-1.30"
    post("6100", "1000", "1.30")
    assert report()["operating_expenses"]["accounts"] == [
        {"account_number": "6100", "name": "Rent", "amount": "0.00"}
    ]
    post(amount="100")
    post("6100", "1000", "99.99")
    assert report()["net_income"] == "-0.01"


def test_both_lines_and_multiple_revenue_accounts(post, report):
    # Example: $15 revenue and $15 rent → net income $0.00.
    post("4100", "6100", "10")
    post("4000", "6100", "5")
    result = report()
    assert result["net_income"] == "0.00"
    assert result["revenue"]["total"] == result["operating_expenses"]["total"] == "15.00"
    assert [row["account_number"] for row in result["revenue"]["accounts"]] == ["4000", "4100"]


@pytest.mark.parametrize("source", ["1100", "2000", "3000"])
def test_balance_sheet_only(post, report, source):
    # Example: Transfer between balance sheet accounts → unchanged income statement.
    before = report()
    assert post(source, "1000").status_code == 201
    assert report() == before


def test_all_workflows(client, post, report):
    # Example: Eight postings → $325 net income, unchanged after a rejected overdraft.
    entries = [
        ("4000", "1000", "1000"), ("1000", "4900", "100"),
        ("1200", "5000", "300"), ("1000", "6100", "200"),
        ("1000", "6000", "150"), ("6100", "1000", "50"),
        ("7000", "1000", "25"), ("1000", "1100", "500"),
    ]
    ids = []
    for entry in entries:
        response = post(*entry)
        assert response.status_code == 201
        ids.append(response.json()["id"])
    assert len(set(ids)) == 8
    history = client.get("/transactions").json()["transactions"]
    assert [row["id"] for row in history] == ids[::-1]
    before = client.app.state.service.snapshot
    result = report()
    assert result["revenue"]["total"] == "900.00"
    assert [a["amount"] for a in result["revenue"]["accounts"]] == ["1000.00", "-100.00"]
    assert result["cost_of_goods_sold"]["total"] == "300.00"
    assert result["gross_profit"] == "600.00"
    assert result["operating_expenses"]["total"] == "300.00"
    assert [a["amount"] for a in result["operating_expenses"]["accounts"]] == ["150.00"] * 2
    assert result["operating_income"] == "300.00"
    assert result["other_income"]["total"] == "25.00"
    assert result["net_income"] == "325.00"
    assert post(amount="150000").status_code == 422
    assert report() == result
    assert client.get("/transactions").json()["transactions"] == history
    assert client.app.state.service.snapshot is before


def test_fractional_interest_example(post, report):
    # Example: $42 operating income plus $0.25 interest → $42.25 net income.
    for entry in [
        ("4000", "1000", "100"), ("1000", "4900", "10"),
        ("1200", "5000", "30"), ("1000", "6100", "20"),
        ("6100", "1000", "2"), ("7000", "1000", "0.25"), ("1000", "1100", "5"),
    ]:
        assert post(*entry).status_code == 201
    assert report()["net_income"] == "42.25"


def test_monthly_reports_reconcile_to_quarter(clock, post, report):
    # Example: Monthly net amounts $80.15, -$40.05 and $55.40 → $95.50 for Q1.
    # Outside-quarter sales catch a report that accidentally includes adjacent dates.
    for day, source, target, amount in [
        ("2025-12-31", "4000", "1000", "999.00"),
        ("2026-01-01", "4000", "1000", "100.25"),
        ("2026-01-31", "1200", "5000", "20.10"),
        ("2026-02-01", "1000", "4900", "10.05"),
        ("2026-02-28", "1000", "6100", "30.00"),
        ("2026-03-01", "6100", "1000", "5.00"),
        ("2026-03-15", "4000", "1000", "50.15"),
        ("2026-03-31", "7000", "1000", "0.25"),
        ("2026-04-01", "4000", "1000", "888.00"),
    ]:
        clock.today = date.fromisoformat(day)
        assert post(source, target, amount).status_code == 201

    months, quarter = reconcile_q1(report)
    assert [month["net_income"] for month in months] == ["80.15", "-40.05", "55.40"]
    assert quarter["net_income"] == "95.50"


def test_imported_quarter_totals_and_expense_breakdown(imported_ledger, report):
    # Example: Sample Q1 2026 → net loss $44,480.14.
    months, quarter = reconcile_q1(report)
    assert [month["net_income"] for month in months] == ["-21529.65", "-13230.25", "-9720.24"]
    assert quarter["revenue"]["total"] == "37850.50"
    assert quarter["cost_of_goods_sold"]["total"] == "14272.75"
    assert quarter["gross_profit"] == "23577.75"
    assert quarter["operating_expenses"]["total"] == "68100.07"
    assert quarter["operating_income"] == "-44522.32"
    assert quarter["other_income"]["total"] == "42.18"
    assert quarter["net_income"] == "-44480.14"

    expenses = quarter["operating_expenses"]["accounts"]
    assert {row["account_number"]: row["amount"] for row in expenses} == {
        "6000": "55500.00",
        "6100": "9000.00",
        "6200": "1099.97",
        "6300": "2500.10",  # Historical marketing costs still count after deactivation.
    }


def test_imported_single_day_with_and_without_activity(imported_ledger, report):
    # Example: Sample March 2 and March 3 reports → net income $8,837.55 and $0.00 respectively.
    assert report("2026-03-02", "2026-03-02")["net_income"] == "8837.55"
    assert report("2026-03-03", "2026-03-03")["net_income"] == "0.00"


def reconcile_q1(report):
    # Example: Q1 report helper → three monthly statements and a quarter with matching totals.
    """Check that monthly rows, subtotals and earnings add up to the quarterly report."""
    months = [
        report("2026-01-01", "2026-01-31"),
        report("2026-02-01", "2026-02-28"),
        report("2026-03-01", "2026-03-31"),
    ]
    quarter = report("2026-01-01", "2026-03-31")

    for metric in ("gross_profit", "operating_income", "net_income"):
        assert sum(Decimal(month[metric]) for month in months) == Decimal(quarter[metric]), metric

    for section in ("revenue", "cost_of_goods_sold", "operating_expenses", "other_income"):
        total = sum(Decimal(month[section]["total"]) for month in months)
        assert total == Decimal(quarter[section]["total"]), section

        by_account = {}
        for month in months:
            for row in month[section]["accounts"]:
                number = row["account_number"]
                by_account[number] = by_account.get(number, 0) + Decimal(row["amount"])
        rows = quarter[section]["accounts"]
        assert len(rows) == len(by_account)
        assert {r["account_number"]: Decimal(r["amount"]) for r in rows} == by_account, section
    return months, quarter
