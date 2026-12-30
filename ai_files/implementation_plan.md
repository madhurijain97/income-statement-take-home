# Implementation plan

Build the UI-only, in-memory version described in [flow.md](flow.md). Use the
[API contracts](entities.md#api) and [business rules](requirements.md).
Where they differ, follow the latest flow. Restarting the server restores
$100,000 per account and an empty journal. Reloading the browser preserves
server state. No historical import, database, local storage or ledger file.

**Scope gap for the take-home.** The [brief](README.md) requires reporting
on supplied historical entries, including Q1 2026. This iteration cannot
produce that result. Keep historical input separate from durable storage.
Neither is needed to demonstrate the UI flows below.

## UI

### 1. Build one page with plain HTML, CSS and JavaScript

- [ ] Create `frontend/index.html`, `frontend/styles.css` and `frontend/app.js`.
  Serve them from FastAPI on the same origin. Use native forms, DOM APIs and
  `fetch`. No framework, bundler or separate frontend server.
- [ ] Put the income statement first, then the entry form and journal history.
  Label all amounts USD. Show a persistent notice that restarting the server
  clears the journal. Do not show balances, login or account management.
- [ ] Use associated labels, keyboard-accessible controls, table captions and
  scoped headers. Announce status changes in a live region. Keep focus on
  the first invalid field. Align currency columns to the right, use tabular
  numerals and allow tables to scroll horizontally on narrow screens.
- [ ] Use a static list of account numbers, names, types, subtypes and active
  flags from the README chart. Use one list for both dropdowns and history
  labels. Keep numbers as strings. Only offer the 14 active accounts.
  The backend independently validates each selection. No account API.
- [ ] Implement a shared JSON request helper. Check HTTP status, read
  `{error, message}` on failure and handle unreachable servers or malformed
  responses. Keep loading and error states independent for each view.
  Insert user text with `textContent`. Format decimal strings by grouping
  digits and preserving cents without converting money to floating point.
- [ ] On load, initialize dropdowns and date controls, then fetch history
  and today's statement independently. Use the local calendar date on the
  same machine as the backend. Avoid UTC date conversion near midnight.

### 2. Generate an income statement

- [ ] Default both required date inputs to today and set today as the maximum.
  Accept equal dates. Reject invalid dates, future dates and start after end.
  Refresh today's limit when submitting after midnight.
- [ ] On submission, build `GET /income-statement?start=YYYY-MM-DD&end=YYYY-MM-DD`
  with `URLSearchParams`. Keep the requested dates with the response. Ignore
  older responses if a newer request is underway.
- [ ] Render the returned dates, account numbers, names, per-account amounts
  and section subtotals. Preserve this order: Revenue, Cost of goods sold,
  Gross profit, Operating expenses, Operating income, Other income, Net income.
  Use the server's totals unchanged. Show negative amounts in parentheses.
- [ ] Keep zero subtotals visible for empty sections. If all account lists
  are empty, show “No activity for this period.” A zero net result alone
  does not mean there was no activity. On error, distinguish unavailable
  results from a valid zero statement and provide a retry.

### 3. Submit a transaction

- [ ] Label the selects “From (credit)” and “To (debit)”. Start each with
  an empty placeholder. Require two distinct accounts. Show today's date
  as read-only and explain that the server assigns it. Description is optional.
- [ ] Use a text amount input with decimal keyboard support. Trim whitespace,
  require digits with an optional decimal point followed by one or two
  digits, and reject all-zero amounts. Reject signs, exponents, commas and
  excess precision. Do not round. Mirror the backend validation cases.
- [ ] Send `POST /transactions` with JSON fields `from_account`, `to_account`,
  `amount` (string) and optional `description`. Do not send IDs, dates,
  balances or journal lines. Disable repeat submission while awaiting the
  response. Keep the page responsive and re-enable submission in all cases.
- [ ] On 201, display the assigned ID, reset the form and refetch history.
  Refresh the last displayed P&L if its range contains the returned date.
  Preserve the selected range. A refresh failure must not suggest that the
  posting failed. Mark the affected view stale and offer a read-only retry.
- [ ] On rejection, retain all input and display the server message.
  On a lost response, tell the user to check history before resubmitting.
  Never retry POST automatically because identical postings are allowed.

### 4. View and verify journal history

- [ ] Call `GET /transactions` with no dates. Display the entire session in
  server order with ID, date, From and To numbers and names, amount and
  description. Render a blank description safely. Show an empty state when
  the array is empty and a separate retry option on failure.
- [ ] Provide no edit, delete, search, pagination or date-filter controls.
- [ ] Browser check: open an empty session, submit the Backend acceptance
  example, verify history and totals without reloading, then reload and
  verify both again. Try a double click, a deliberate repeat, a rejected
  amount and a description containing HTML. Check keyboard and narrow-screen
  use. Verify independent loading and error states with the server offline.

## Backend

### 1. Establish the application and state

- [ ] Use Python, FastAPI, Pydantic, Uvicorn, pytest and HTTPX for the
  FastAPI test client. Record tested versions in `requirements.txt`.
  Use `backend/__init__.py` and an app factory in `backend/main.py`.
  Instantiate one service per app so tests can start with isolated state.
- [ ] Serve `/` as the HTML page and mount only the frontend directory at
  `/static`. Resolve paths relative to the source file. Keep the three API
  routes at the root. Bind to localhost with one worker. Avoid auto-reload
  during demos because process restarts discard data.
- [ ] In `backend/account.py`, define account type and subtype enums and an
  Account dataclass with number, name, type, subtype, active flag and integer
  balance in cents. Initialize fresh objects from the 15 predefined README
  accounts, including inactive 6300. Do not load historical entries.
- [ ] In `backend/transaction_service.py`, initialize a map keyed by account
  number and a list in posting order. Set every balance to 10,000,000 cents.
  Inject a callable for today's local date so tests can freeze time.
- [ ] In `backend/transaction.py`, define an immutable Transaction with ID,
  date, From and To numbers, amount in cents and optional description.
  Generate a credit to From and a debit to To for the same amount on demand.
  Use temporary line values without separate IDs or stored balances.

### 2. Implement posting and history

- [ ] Define a strict request model. Reject extra fields, including supplied
  dates and IDs. Require nonblank string account numbers and a string amount.
  After trimming, match `[0-9]+(?:[.][0-9]{1,2})?` against the whole amount.
  Split the string, right-pad fractional digits to two and construct positive
  integer cents. Serialize all money as signed decimal strings with exactly
  two fractional digits using integer arithmetic. Never use floats.
- [ ] Centralize debit and credit effects in Account. Debits increase assets
  and expenses and decrease liabilities, equity and revenue. Credits reverse
  those effects. Use the same calculation for preview and application.
- [ ] Implement `create_transaction` and `process_transaction` as a single
  synchronous posting path. Serialize submissions in arrival order in the
  single process. With async routes, use one shared asyncio lock for posting
  and read snapshots. Do not await external work inside the critical section.
- [ ] Check both accounts exist, are active and distinct. Allow any account
  type combination. Assign the server date and a unique session ID. Verify
  two equal, opposite lines on distinct accounts. Compute both new balances
  from the latest state. Accept exactly zero and reject either side below zero.
- [ ] Stage replacement accounts and the appended journal in a new state
  object. Prepare the response before swapping the service's state reference
  once. A failed validation or calculation leaves both balances and history
  unchanged. Return 201 with the created transaction. Identical valid inputs
  get distinct IDs. No background work or persistence on this path.
- [ ] Implement `get_transactions` using a consistent snapshot. Return 200
  with `{"transactions": []}` or the full visible list. Exclude entries
  involving inactive accounts. Sort by date descending, then newest insertion
  first. Use insertion order rather than IDs to break ties.
- [ ] Use the same transaction serializer for POST and GET. Include `id`,
  ISO `date`, `from_account`, `to_account`, `amount` and `description`.
  Return an empty string for an omitted description. Disable caching of
  journal and report responses so successful posts appear on the next read.

### 3. Compute the read-only report

- [ ] In `backend/profit_and_loss.py`, use one ProfitAndLoss class per
  request. Require strict ISO calendar dates, both inclusive, with
  `start <= end <= today`. Take one consistent snapshot of accounts and
  transactions. Never read current balances to calculate income.
- [ ] Scan posted entries in range once. Process each line independently.
  For revenue use credits minus debits. For expenses use debits minus
  credits. Ignore balance-sheet lines, even when the other line contributes.
  Accumulate by account number before grouping by subtype.

| Account subtype | Response section | Treatment |
| --- | --- | --- |
| operating_revenue | revenue | Regular revenue |
| contra_revenue | revenue | Same revenue formula, so a debit reduces revenue once |
| cogs | cost_of_goods_sold | Expense |
| operating_expense | operating_expenses | Expense, including credits that reduce expense |
| other_income | other_income | Revenue reported below operating income |
| balance_sheet | None | Exclude |

- [ ] Include accounts with activity, even if their net amount is zero.
  Sort by account number. Return each section as `{accounts, total}` with
  rows containing `account_number`, `name` and `amount`. For empty sections
  use an empty array and `"0.00"`. Include `start` and `end` in the response.
- [ ] Compute `gross_profit = revenue - cost_of_goods_sold`,
  `operating_income = gross_profit - operating_expenses` and
  `net_income = operating_income + other_income` from section totals.
  Allow losses. Return 200 without mutating accounts or transaction order.

### 4. Handle failures consistently

- [ ] Map FastAPI request validation errors to the documented 400 response
  instead of the default 422 detail array. Use `{error, message}` for all
  API failures. Log rejected requests with a reason. Log unexpected exceptions
  server-side and return a generic message without exposing traces or memos.

| Status | Example code | Trigger |
| --- | --- | --- |
| 400 | INVALID_INPUT | Missing, malformed or unexpected fields, invalid amount |
| 400 | INVALID_DATE_RANGE | Missing, invalid, reversed or future report dates |
| 404 | ACCOUNT_NOT_FOUND | Unknown account number |
| 422 | INACTIVE_ACCOUNT | Either account is inactive |
| 422 | SAME_ACCOUNT | From and To are identical |
| 422 | INSUFFICIENT_BALANCE | Either proposed balance is negative |
| 500 | INTERNAL_ERROR | Unexpected processing failure |

### 5. Verify and document

- [ ] `tests/test_transaction_service.py` — Parameterize all five account
  types in both directions. Cover a one-cent posting, exact depletion,
  overdraft on either side, inactive and missing accounts, duplicates and
  failure followed by success. Compare both balances and full history before
  and after rejection. Confirm competing withdrawals cannot both spend the
  same funds.
- [ ] `tests/test_profit_and_loss.py` — Use fixed dates and hand-calculated
  examples. Exercise both boundaries, a single day, out-of-range activity,
  returns, expense credits, other income, zero activity, net-zero activity,
  losses and balance-sheet transfers. Repeat reads and assert unchanged state.
- [ ] `tests/test_api.py` — Verify all three routes, exact response shapes,
  status codes, error bodies, date validation, newest-first ordering and
  immediate read-after-write. Test amounts `"1"`, `"1.2"`, `"0.01"`, `"0"`,
  `"-1"`, `"1.000"`, `"1e3"` and a JSON number. Verify fresh app instances
  reset all state and the frontend assets load.
- [ ] **Acceptance example.** In a fresh session post these transactions
  in order, then query today. Check each account row and subtotal against
  these independent expectations.

| From | To | USD | Expected effect |
| --- | --- | ---: | --- |
| 4000 | 1000 | 100.00 | Product revenue +100.00 |
| 1000 | 4900 | 10.00 | Returns reduce revenue by 10.00 |
| 1200 | 5000 | 30.00 | Cost of goods sold +30.00 |
| 1000 | 6100 | 20.00 | Rent +20.00 |
| 6100 | 1000 | 2.00 | Rent credit reduces expense by 2.00 |
| 7000 | 1000 | 0.25 | Other income +0.25 |
| 1000 | 1100 | 5.00 | No income statement effect |

Expected revenue is $90.00, gross profit $60.00, operating expenses $18.00,
operating income $42.00 and **net income $42.25**. History contains seven
entries, last submission first. A rejected overdraft leaves all results intact.

- [ ] Verify normal UI operations complete in under five seconds on the small
  dataset. Restart the server and confirm empty history, zero P&L and reset
  balances. No authentication, scaling, failover or uptime SLA in this phase.
- [ ] Document tested Python and browser versions, virtual environment setup,
  `python -m pip install -r requirements.txt`, `python -m uvicorn backend.main:app --workers 1`,
  the local URL and `python -m pytest` in the README. Verify from a clean setup.
- [ ] For the later take-home submission, track the historical data gap in
  `NOTES.md`. Validate posted entries, compound lines, inactive accounts and
  draft/void exclusions before reporting a Q1 figure. Follow the README's
  time limit, one-page notes and walkthrough instructions.
