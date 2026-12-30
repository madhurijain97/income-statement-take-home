# Test plan

Cover both layers. Automate accounting, state transitions and HTTP contracts
with pytest. Check the vanilla JavaScript UI manually in a browser for the
MVP. A browser automation suite can follow once the workflows stabilize.

This is a plan for the [fresh-state implementation](implementation_plan.md).
Checkboxes track execution. Historical JSON import, persistence, recovery,
authentication and account management are deferred.

## Automated backend tests

### Setup and priorities

- Put a fresh app factory fixture, FastAPI TestClient, controllable local
  date and valid request builder in `tests/conftest.py`. Start each test
  with 15 accounts at 10,000,000 cents each, 6300 inactive and no postings.
- Freeze today at 2026-03-31 unless testing a date boundary. Advance the
  clock between POSTs to build multi-day history. Never add a test-only API.
- Use `pytest.mark.parametrize` for account types, invalid inputs and date
  cases. Compute expected results independently of production helpers.
- Run `python -m pytest -q` from the repository root after implementation.
  P0 covers financial correctness and the three workflows. P1 covers
  validation, errors and lifecycle. P2 covers overlapping requests and timing.

### P0 · Account rules — tests/test_account.py

Test each column independently from a fresh $100,000 balance, posting $100.
Verify that checking whether a posting is allowed never mutates the account.

| Type | After debit | After credit |
| --- | ---: | ---: |
| Asset | 100,100.00 | 99,900.00 |
| Liability | 99,900.00 | 100,100.00 |
| Equity | 99,900.00 | 100,100.00 |
| Revenue | 99,900.00 | 100,100.00 |
| Expense | 100,100.00 | 99,900.00 |

### P0 · Posting integrity — tests/test_transaction_service.py

- [ ] From is credited and To is debited exactly once for equal amounts.
  Verify both resulting balances and one immutable history entry.
- [ ] Allow distinct accounts of the same type, such as Cash to Receivables.
- [ ] Allow exact depletion. From a fresh state, post 100,000.00 from
  1000 to 6100, then reject another 0.01.
- [ ] Test each overdraft independently with 100,000.01. Use 1000 to 6100
  to overdraw From and 4000 to 2000 to overdraw To. Only the latter
  account decreases in the second case.
- [ ] Submit 60,000.00 then 45,000.00 from 1000 to 6100. Only the first
  succeeds. A subsequent 40,000.00 succeeds.
- [ ] For each rejection, compare snapshots of all balances, full history
  and today's P&L before and after. Verify no partial update, a logged
  failure and successful processing of the next valid request.
- [ ] Check exact cents for 0.10 + 0.20 = 0.30, 100 postings of 0.01 = 1.00
  and a 100.00 expense followed by a 99.99 credit = 0.01 net expense.

### P0 and P1 · HTTP contracts — tests/test_api.py

**POST /transactions**

- [ ] Send string fields `from_account`, `to_account`, `amount` and optional
  `description`. Expect 201, a unique ID, today's ISO date, both account
  numbers, a two-decimal string and the original description or empty string.
- [ ] Accept "1", "1.2", "1.20" and "0.01". Verify normalized responses.
  Submit the same valid request twice and require two distinct IDs.
- [ ] Parameterize failures below. Assert the exact HTTP status, stable
  `error` code and a useful nonempty `message`. Test invalid accounts on
  either side by calling the API directly, bypassing the dropdowns.

| Input or condition | Status | Error |
| --- | --- | --- |
| Missing required field, null or blank account, malformed JSON | 400 | INVALID_INPUT |
| Unexpected field, including client-supplied ID or date | 400 | INVALID_INPUT |
| Missing, blank, null, numeric JSON or nonnumeric amount | 400 | INVALID_INPUT |
| "0", "0.00", "-1", "10.999", "10.000", "1e3", "+1", "1,000" | 400 | INVALID_INPUT |
| Unknown account | 404 | ACCOUNT_NOT_FOUND |
| Inactive account 6300 | 422 | INACTIVE_ACCOUNT |
| Identical account numbers | 422 | SAME_ACCOUNT |
| Either balance would become negative | 422 | INSUFFICIENT_BALANCE |
| Simulated exception while preparing the update | 500 | INTERNAL_ERROR |

For the simulated failure, check that no traceback or memo is exposed and
no state changed. Configure the test client to return server errors for this case.

**GET /transactions**

- [ ] Expect 200 and `{"transactions":[]}` on startup. No dates are needed.
- [ ] After one POST, expect the same serialized transaction immediately.
  Verify all six fields, including an omitted description serialized as "".
- [ ] Across multiple dates, return all visible session entries newest first.
  Reverse insertion order within a day. Keep distinct duplicates.
- [ ] Exclude rejected entries and entries involving inactive accounts.
  Use a service fixture for the latter since the UI cannot create them.
- [ ] Repeat the GET. Verify identical results and unchanged internal state.

**GET /income-statement?start=YYYY-MM-DD&end=YYYY-MM-DD**

- [ ] Expect 200 for a valid range, including equal dates and an end of today.
  Assert both dates, four section objects with accounts and totals, three
  derived totals, account numbers and names, and exact two-decimal strings.
- [ ] Post revenue of 1.00, 2.00, 4.00 and 8.00 on March 28–31 respectively.
  March 29–30 must return 6.00, March 30 alone 4.00 and March 27 alone zero.
  This checks both inclusive boundaries and both exclusions.
- [ ] Expect 400 and INVALID_DATE_RANGE for either missing date, malformed
  format, February 30, reversed dates, a future end or a wholly future range.
- [ ] Repeat a report and verify balances, journal order and amounts remain
  unchanged. After a new posting, only ranges covering its date should change.

### P0 · Report calculations — tests/test_profit_and_loss.py

- [ ] Empty period returns empty account lists and zero totals. Opening
  balances never appear in earnings.
- [ ] Aggregate repeated postings per account and multiple accounts per
  subtype. Sort rows by account number. Keep a net-zero row with activity.
- [ ] Revenue credits increase revenue. Debit sales returns reduce it once.
  Expense debits increase costs and credits reduce them.
- [ ] COGS reduces gross profit. Rent reduces operating income without
  changing gross profit. Interest increases only other income and net income.
- [ ] Transfers between assets and postings from liabilities or equity to
  cash have no P&L impact. When both lines affect income, include both.
- [ ] Verify a net loss, break-even and a profitable period. Distinguish
  break-even with activity from an empty period.

### P0 · All three APIs together — tests/test_api.py

Start fresh. Post the following amounts in order on the same day through
the HTTP API. Expect eight 201 responses with unique IDs.

| From (credit) | To (debit) | USD |
| --- | --- | ---: |
| 4000 Product Revenue | 1000 Cash | 1000.00 |
| 1000 Cash | 4900 Sales Returns & Discounts | 100.00 |
| 1200 Inventory | 5000 Cost of Goods Sold | 300.00 |
| 1000 Cash | 6100 Rent | 200.00 |
| 1000 Cash | 6000 Salaries | 150.00 |
| 6100 Rent | 1000 Cash | 50.00 |
| 7000 Interest Income | 1000 Cash | 25.00 |
| 1000 Cash | 1100 Accounts Receivable | 500.00 |

- [ ] History returns the eight IDs in reverse submission order.
- [ ] Query today. Require product revenue 1,000.00 and returns −100.00,
  totaling 900.00. COGS of 300.00 leaves gross profit of 600.00.
  Rent of 150.00 and salaries of 150.00 leave operating income of 300.00.
  Interest of 25.00 gives **net income of $325.00**.
- [ ] Attempt 150,000.00 from Cash to Rent. Expect 422, unchanged balances,
  the same eight entries and an identical statement.
- [ ] Keep the separate seven-posting $42.25 example in
  [implementation_plan.md](implementation_plan.md) as a second regression case.

### Lifecycle and reliability

- [ ] P1 — Create a second app after posting to the first. Check independent
  balances and journals. Restarting resets the app, while GETs do not.
- [ ] P2 — Submit two overlapping 75,000.00 Cash-to-Rent requests against
  100,000.00 Cash. Exactly one succeeds. Cash ends at 25,000.00. Readers see
  only the complete before or after state.
- [ ] P2 — Measure each workflow on the normal small dataset. Target under
  five seconds per operation. Keep timing separate from deterministic tests.

## Manual frontend tests

Run against a fresh local server. Use browser developer tools to check
requests and simulate network failures. Repeat the main workflow at a narrow
viewport and with keyboard navigation.

| Check | Expected behavior |
| --- | --- |
| Open page | Reset notice, today's dates, empty journal and zero report. No balance or account-management controls. |
| Inspect both selects | Each lists the same 14 active accounts. Marketing (legacy) 6300 is absent. No separate inactive-account UI error is needed. |
| Invalid form | Missing or identical selections, blank, zero, negative or over-precision amounts show useful errors without sending a POST. |
| Valid form | Optional description can be blank. Send string amounts, no ID or date. Show confirmation, reset form and refresh history and applicable P&L. |
| Slow submission | Disable repeat submission while pending. A double-click sends one POST. A later deliberate repeat creates another entry. |
| Rejected posting | Preserve input, show the server error, re-enable Submit and keep prior results unchanged. |
| Lost response | Never retry POST automatically. Prompt the user to check history. A failed refresh after a confirmed POST must not report posting failure. |
| History | Verify all six fields, newest first, two decimals and literal display of HTML-like descriptions. |
| Date controls | Missing, reversed and future dates prevent submission. Equal dates work. A slow older response cannot overwrite newer results. |
| Report | Check the eight-posting example above, section order, subtotals, parentheses for negatives, zero activity and break-even. |
| Failed read | Show a retry option distinct from empty results. Other views remain usable. |
| Reload and restart | Browser reload retains data. Server restart clears it. |
| Accessibility | Verify labels, focus on the first invalid field, status announcements and readable tables at narrow widths. |
