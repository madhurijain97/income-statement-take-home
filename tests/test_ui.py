"""Browser tests against a fresh FastAPI app. Optional Playwright dependency."""
import json
import re
import socket
from datetime import date, timedelta
from threading import Thread
from time import monotonic, sleep

import pytest
import uvicorn

from backend.main import create_app

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect


@pytest.fixture(scope="module")
def browser():
    # Example: Browser fixture → Chromium instance for UI tests.
    with playwright.sync_playwright() as driver:
        chromium = driver.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def server_url():
    # Example: Local server on an available port → URL such as http://127.0.0.1:8000/.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(create_app(), log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 10
            while not server.started:
                assert thread.is_alive() and monotonic() < deadline, "Server failed to start"
                sleep(0.02)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}/"
        finally:
            server.should_exit = True
            thread.join(timeout=5)


@pytest.fixture
def page(browser, server_url):
    # Example: Browser and fresh server URL → tab showing an empty journal.
    tab = browser.new_page()
    try:
        tab.goto(server_url)
        expect(tab.locator("#net-income")).to_have_text("$0.00")
        expect(tab.locator("#history-status")).to_contain_text("No entries")
        yield tab
    finally:
        tab.close()


def fill_entry(page, amount="10.25", source="1000", target="6100"):
    # Example: fill_entry(page) → Cash credit, Rent debit and amount "10.25" ready to submit.
    page.get_by_label("Credit Account").select_option(source)
    page.get_by_label("Debit Account").select_option(target)
    page.get_by_label("Amount (USD)").fill(amount)


def test_balance_directions_follow_account_type_and_posting_side(page):
    # Example: Select Cash as credit and Rent as debit → ↓ Decrease and ↑ Increase.
    for number, credit, debit in [
        ("1000", "↓ Decrease", "↑ Increase"),
        ("2000", "↑ Increase", "↓ Decrease"),
        ("3000", "↑ Increase", "↓ Decrease"),
        ("4000", "↑ Increase", "↓ Decrease"),
        ("6100", "↓ Decrease", "↑ Increase"),
    ]:
        page.get_by_label("Credit Account").select_option(number)
        expect(page.locator("#from-impact")).to_have_text(credit)
        page.get_by_label("Debit Account").select_option(number)
        expect(page.locator("#to-impact")).to_have_text(debit)


def test_form_validation_without_a_request(page):
    # Example: Submit "1.000" → amount field focused and no POST request.
    submissions = []

    def record_post(request):
        # Example: POST /transactions → append the request URL to submissions.
        if request.method == "POST":
            submissions.append(request.url)

    page.on("request", record_post)
    for selector in ("#from", "#to"):
        expect(page.locator(selector + ' option[value="1000"]')).to_have_text("1000 · Cash (Asset)")
        expect(page.locator(selector + ' option[value="6100"]')).to_have_text("6100 · Rent (Expense)")
        expect(page.locator(selector + " option:not([disabled])")).to_have_count(14)
        expect(page.locator(selector + ' option[value="6300"]')).to_have_count(0)
    submit = page.get_by_role("button", name="Post entry")
    submit.click()
    expect(page.locator("#from")).to_be_focused()
    fill_entry(page, target="1000")
    submit.click()
    expect(page.locator("#entry-status")).to_contain_text("different")
    for value in ("", "0", "-1", "1.000", "1e3"):
        fill_entry(page, value)
        submit.click()
        expect(page.locator("#amount")).to_be_focused()
    assert submissions == []


def test_post_refresh_and_reload(page):
    # Example: Submit $10.25 rent and reload → one journal row remains.
    fill_entry(page)
    page.get_by_label("Description").fill("<b>Rent</b>")
    with page.expect_request(lambda req: req.method == "POST") as captured:
        page.get_by_role("button", name="Post entry").click()
    assert captured.value.post_data_json == {
        "from_account": "1000", "to_account": "6100", "amount": "10.25",
        "description": "<b>Rent</b>",
    }
    expect(page.locator("#entry-status")).to_contain_text("TXN-000001")
    expect(page.locator("#prepare")).to_be_disabled()
    expect(page.locator("#amount")).to_have_value("")
    expect(page.locator("#from-impact")).to_be_empty()
    expect(page.locator("#to-impact")).to_be_empty()
    expect(page.locator("#history-rows")).to_contain_text("<b>Rent</b>")
    expect(page.locator("#history-rows b")).to_have_count(0)
    expect(page.locator(".statement-impact")).to_have_text("Balance sheet + P&L")
    expect(page.locator("#net-income")).to_have_text("($10.25)")
    page.reload()
    expect(page.locator("#history-rows tr")).to_have_count(1)
    expect(page.locator("#net-income")).to_have_text("($10.25)")
    fill_entry(page, "100000")
    page.get_by_role("button", name="Post entry").click()
    expect(page.locator("#entry-status")).to_contain_text("negative")
    expect(page.locator("#amount")).to_have_value("100000")
    expect(page.locator("#history-rows tr")).to_have_count(1)


def test_date_validation_and_read_retry(page):
    # Example: Reversed dates → validation message asking for a valid start date.
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    page.locator("#end").fill(yesterday)
    run = page.get_by_role("button", name="Run report")
    run.click()
    expect(page.locator("#report-status")).to_contain_text("start date")
    page.locator("#start").fill(yesterday)
    page.route(re.compile(r"/income-statement[?]"), lambda route: route.abort(), times=1)
    run.click()
    expect(page.locator("#retry-report")).to_be_visible()
    page.locator("#retry-report").click()
    expect(page.locator("#report-status")).to_contain_text("No activity")
    expect(page.locator("#report-period")).to_contain_text(yesterday)


def test_lost_response_and_failed_refresh(page):
    # Example: Lost posting response → prompt to check history before retrying.
    fill_entry(page)
    submit = page.get_by_role("button", name="Post entry")
    page.route("**/transactions", lambda route: route.abort(), times=1)
    submit.click()
    expect(page.locator("#entry-status")).to_contain_text("Check history")
    expect(submit).to_be_enabled()
    expect(page.locator("#amount")).to_have_value("10.25")
    page.route(re.compile(r"/income-statement[?]"), lambda route: route.abort(), times=1)
    submit.click()
    expect(page.locator("#retry-report")).to_be_visible()
    expect(page.locator("#entry-status")).to_contain_text("TXN-000001")
    expect(page.locator("#history-rows tr")).to_have_count(1)
    page.locator("#retry-report").click()
    expect(page.locator("#net-income")).to_have_text("($10.25)")


def test_repeat_clicks_and_break_even_on_small_screen(page):
    # Example: Two immediate submits for $12.34 → one posting and break-even net income.
    page.set_viewport_size({"width": 390, "height": 844})
    fill_entry(page, "12.34", "4000", "6100")
    # Dispatch both events in one browser task before the response can arrive.
    page.locator("#entry").evaluate("form => { form.requestSubmit(); form.requestSubmit(); }")
    expect(page.locator("#history-rows tr")).to_have_count(1)
    expect(page.locator(".statement-impact")).to_have_text("P&L")
    expect(page.locator("#statement")).to_contain_text("Product Revenue")
    expect(page.locator("#statement")).to_contain_text("Rent")
    expect(page.locator("#net-income")).to_have_text("$0.00")
    expect(page.locator("#report-status")).to_have_text("")
    fill_entry(page, "12.34", "4000", "6100")
    page.get_by_role("button", name="Post entry").click()
    expect(page.locator("#history-rows tr")).to_have_count(2)
    expect(page.locator("#history-rows tr").first).to_contain_text("TXN-000002")
    expect(page.locator("#statement")).to_contain_text("$24.68")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def select_ledger(page, payload):
    # Example: JSON bytes → file chooser displays ledger.json for confirmation.
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Prepare historical data").click()
    chooser.value.set_files({
        "name": "ledger.json", "mimeType": "application/json", "buffer": payload,
    })
    expect(page.locator("#filename")).to_have_text("ledger.json")


def test_historical_file_and_quarter(page, ledger_file):
    # Example: Import sample and select Q1 → Marketing appears in P&L while JE-008 stays hidden.
    payload = ledger_file.read_bytes()
    select_ledger(page, payload)
    page.locator("#cancel-import").click()
    expect(page.locator("#prepare")).to_be_enabled()
    select_ledger(page, payload)
    page.locator("#confirm-import").click()
    expect(page.locator("#company")).to_have_text("Northwind Coffee Roasters")
    expect(page.locator("#import-status")).to_have_text("22 posted · 3 skipped · 0 rejected.")
    expect(page.locator("#prepare")).to_be_disabled()
    expect(page.locator("#history-rows > tr")).to_have_count(21)
    expect(page.locator("#history-rows")).not_to_contain_text("JE-008")
    rows = page.locator("#history-rows > tr")
    transfer = rows.filter(has_text="JE-013")
    compound = rows.filter(has_text="JE-016")
    expect(transfer.locator(".statement-impact")).to_have_text("Balance sheet")
    expect(compound.locator(".statement-impact")).to_have_text("Balance sheet + P&L")
    page.get_by_text("View 3 journal lines").click()
    expect(page.locator(".lines tbody tr")).to_have_count(3)
    expect(page.locator(".lines")).to_contain_text("$14,850.00")
    page.locator("#quarter").click()
    expect(page.locator("#net-income")).to_have_text("($44,480.14)")
    expect(page.locator("#statement")).to_contain_text("Marketing (legacy)")
    expect(page.locator('#to option[value="6300"]')).to_have_count(0)
    page.reload()
    expect(page.locator("#company")).to_have_text("Northwind Coffee Roasters")
    expect(page.locator("#prepare")).to_be_disabled()


def test_import_retry_partial_success_and_new_accounts(page, ledger_data):
    # Example: Retry with one bad entry and renamed Cash → one rejection and New cash in history.
    select_ledger(page, b"{")
    page.locator("#confirm-import").click()
    expect(page.locator("#import-status")).to_contain_text("valid UTF-8")
    expect(page.locator("#prepare")).to_be_enabled()
    ledger_data["accounts"][0].update(number="0007", name="New cash")
    first = ledger_data["journal_entries"][0]
    ledger_data["journal_entries"] = [first, dict(first, id="<b>bad</b>", lines=[])]
    select_ledger(page, json.dumps(ledger_data).encode())
    page.locator("#confirm-import").click()
    expect(page.locator("#import-status")).to_contain_text("1 rejected")
    page.locator("#rejections summary").click()
    expect(page.locator("#error-list")).to_contain_text("<b>bad</b>")
    expect(page.locator("#error-list b")).to_have_count(0)
    expect(page.locator('#from option[value="1000"]')).to_have_count(0)
    fill_entry(page, source="0007")
    page.locator("#post").click()
    expect(page.locator("#net-income")).to_have_text("($10.25)")
    expect(page.locator("#history-rows")).to_contain_text("New cash")


def test_stale_tab_cannot_replace_manual_post(page):
    # Example: Manual posting in another tab followed by an import → HTTP 409.
    select_ledger(page, b"{}")
    response = page.request.post(page.url + "transactions", data={
        "from_account": "1000", "to_account": "6100", "amount": "25",
    })
    assert response.status == 201
    with page.expect_response(lambda r: r.url.endswith("/import")) as conflict:
        page.locator("#confirm-import").click()
    assert conflict.value.status == 409
    expect(page.locator("#prepare")).to_be_disabled()
    expect(page.locator("#net-income")).to_have_text("($25.00)")


def test_failed_metadata_refresh_after_import(page, ledger_data):
    # Example: Failed account refresh after import → posting disabled until refresh succeeds.
    select_ledger(page, json.dumps(ledger_data).encode())
    page.route("**/accounts", lambda route: route.abort(), times=1)
    page.locator("#confirm-import").click()
    expect(page.locator("#retry-accounts")).to_be_visible()
    expect(page.locator("#prepare")).to_be_disabled()
    expect(page.locator("#post")).to_be_disabled()
    page.locator("#retry-accounts").click()
    expect(page.locator("#company")).to_have_text("Northwind Coffee Roasters")
    expect(page.locator("#post")).to_be_enabled()
    expect(page.locator("#prepare")).to_be_disabled()


def test_lost_import_response_and_repeated_click(page, ledger_data):
    # Example: Double confirmation with a lost response → one request and 22 postings recovered.
    def lose_confirmation(route):
        # Example: Successful import response → abort delivery to simulate a lost confirmation.
        assert route.fetch().status == 200
        route.abort()

    requests = []

    def record_import(request):
        # Example: Request ending in /import → append its URL to the request list.
        if request.url.endswith("/import"):
            requests.append(request.url)

    page.on("request", record_import)
    page.route("**/import", lose_confirmation, times=1)
    select_ledger(page, json.dumps(ledger_data).encode())
    page.locator("#confirm-import").evaluate("button => { button.click(); button.click(); }")
    expect(page.locator("#company")).to_have_text("Northwind Coffee Roasters")
    expect(page.locator("#import-status")).to_contain_text("22 posted")
    assert len(requests) == 1
    expect(page.locator("#prepare")).to_be_disabled()
