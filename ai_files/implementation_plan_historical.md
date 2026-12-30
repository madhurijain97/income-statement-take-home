# Historical data implementation plan

Extend the [UI-only implementation](implementation_plan.md) with one optional
initialization from a user-selected JSON file. The $100,000 opening balance
is implemented. The import, new API contracts and browser changes below
are planned work. The [repository brief](../README.md) defines the input format.

## Decisions and scope

| Decision | Behavior |
| --- | --- |
| Initialization | Start with the predefined accounts and an empty journal. Offer **Prepare historical data** immediately. No automatic file loading. |
| Session | One running backend instance shared by all tabs. A browser refresh keeps state. A server restart clears it. Run one worker. |
| Eligibility | A successful manual posting or a successful import permanently disables import for that session. Failed posts, cancelled selection, reads and failed imports leave eligibility unchanged. |
| Account source | A successful import replaces the predefined chart with the entire uploaded chart. Never merge accounts by name or number. |
| Opening balances | Initialize every account to $100,000.00 (10,000,000 cents) exactly once. Use the same constant for both paths. The fixture has no opening balances. This is an artificial starting point for validation, excluded from earnings. |
| Ordering | Validate dates, then stable-sort by date ascending before any balance changes. Preserve file order on ties. Process one complete entry at a time. |
| Eligibility of lines | Historical postings may reference currently inactive accounts. They remain inactive for manual postings. All accounts must exist. |
| Balances | Reject the entire entry if any resulting balance would be negative. Exactly zero is valid. Never auto-fund, round or silently alter a posting. |
| Status | Only posted entries affect balances and P&L. Manual entries are posted automatically. Ignore drafts and voids for accounting. |
| Storage | Keep the session in memory. Do not overwrite the supplied file or add persistence, recovery, authentication or account editing. |

### Proposed defaults for decisions still open

- Permit manual entries after import against the loaded chart. A later import
  is still forbidden. Treat a session with only manual entries exactly as today.
- Keep the current history rule hiding entries involving inactive accounts.
  Include those postings in the P&L and import summary. Show other posted
  historical entries in history, including compound entries. Confirm this
  presentation choice before changing history visibility.
- Reject an invalid file or chart as a whole. For a valid chart, reject
  malformed entries individually and continue. Show warnings before users
  rely on a partial report. If no posted entry is accepted, return an error
  and allow a corrected upload. A partial success consumes the one import.
- Treat unknown statuses, duplicate source IDs and future-dated historical
  entries as invalid. Retain the first occurrence of an ID in file order.
  Distinct IDs with identical content are legitimate. These are proposed
  input rules, separate from the supplied dataset's accounting conventions.

## Backend

### 1. Model a posted entry without losing compound lines

- [ ] In `backend/transaction.py`, keep the existing two-account Transaction
  constructor for manual requests. Give it a posted status by default.
  Introduce an immutable historical entry with ID, accounting date, memo,
  posted status and a tuple of JournalLine values in original order.
- [ ] Use a shared interface for ID, date, description, status and
  `get_journal_lines()`. Allow the Ledger transaction tuple to hold either
  kind. Update every consumer currently assuming `from_account` and
  `to_account`, especially history visibility and response serialization.
- [ ] Keep JE-016 as one ID with three lines. Receivables debit 14,850.00,
  discounts debit 150.00 and revenue credit 15,000.00 must post together.
  Do not split it into synthetic transfers or lose the discount.
- [ ] Retain integer cents throughout. Extract a shared decimal-string parser
  permitting zero for an unused line side. Keep the manual positive-amount
  rule. Reject JSON numbers for money, signs, exponents, missing amounts and
  more than two decimal places. Never coerce invalid money to zero.

### 2. Parse and validate the file

- [ ] Save the exact README data block as a future `ledger.json` fixture.
  The app only reads content submitted by the user. Never accept a server
  path or interpret a filename as a command.
- [ ] Add `backend/historical_loader.py`. Accept a UTF-8 JSON object with
  `company`, `currency`, `accounts` and `journal_entries`. Require USD, a
  nonempty account array and an entry array. Reject malformed JSON, missing
  structure and ambiguous account definitions before touching live state.
- [ ] Build the account map using string `number`, nonblank `name`, valid
  `type`, compatible `subtype` and a strict boolean `is_active`. Keep leading
  zeros. Reject duplicate account numbers. Assets, liabilities and equity
  use balance_sheet. Revenue uses operating_revenue, contra_revenue or
  other_income. Expenses use cogs or operating_expense. Reject unknown
  classifications. Use the Account default balance, never a file override.
- [ ] Keep source index for diagnostics. Read ID and status. Count draft and
  void separately, without posting. Validate remaining dates as real ISO
  calendar dates. Sort valid posted candidates before replay. JE-007 precedes
  JE-006 chronologically even though it appears later in the file.
- [ ] For each posted candidate, preserve its ID, date and optional memo.
  Require at least two lines and two distinct account numbers. Each line
  must reference an existing account and have exactly one positive side
  and one zero side. Total debit cents must equal total credit cents.
  Reject the whole entry on any line error. Report the source ID or index
  and stable reason code. Avoid logging uploaded content or free-text memos.

### 3. Reuse posting rules and publish one consistent result

- [ ] In `backend/account.py`, keep one implementation of debit and credit
  signs. Separate permission to post today from balance arithmetic. Only
  the internal import path can bypass the active flag. Never accept a
  client-controlled bypass flag on `POST /transactions`.
- [ ] Apply each historical entry to a candidate ledger. Aggregate signed
  changes per account before checking final balances so line order cannot
  cause a false overdraft. Compute replacements for all affected accounts
  first. Append the entry and apply replacements only when all pass.
  Continue from the last accepted state on rejection.
- [ ] In `backend/transaction_service.py`, keep initialization metadata with
  the immutable Ledger snapshot. Add a source flag and last import summary.
  Derive `can_import` from no successful import and no manual entries.
  Do not infer eligibility from the visible history or selected dates.
- [ ] Serialize import and manual posting using the existing writer lock.
  Recheck eligibility inside the lock. Build the candidate chart, journal
  and summary privately. Publish once after a successful replay. Reads see
  the previous or completed snapshot. Unexpected exceptions preserve the
  original state. Never invoke the public POST route in a loop.
- [ ] Reserve uploaded IDs. The existing length-based manual ID generator
  can collide with an uploaded TXN-prefixed ID. Advance the next sequence
  to an unused value under the same lock. Test a deliberate collision.
- [ ] In `backend/profit_and_loss.py`, aggregate posted lines by accounting
  date, inclusive. Never use visible history to generate reports. Keep
  inactive account activity, ignore balance-sheet lines, and exclude opening
  balances. Preserve the existing response keys and two-decimal strings.

### 4. API contracts

| Route | Planned behavior |
| --- | --- |
| POST /import | Accept the selected file contents as application/json. Return 200 with counts and diagnostics. No multipart dependency or filesystem access required. |
| GET /accounts | Return company, currency, can_import, last import summary and active account metadata for both selects. Omit balances. Only this endpoint supplies dropdown data. |
| POST /transactions | Preserve request and response fields. Continue enforcing today's date, distinct active accounts and positive amounts. A successful write closes initialization. |
| GET /transactions | Preserve the transactions envelope and existing simple rows. For compound entries include ID, date, description, status, total debits as amount and original lines. Use null From and To, never invent a pair. |
| GET /income-statement | Keep the current contract and inclusive start/end dates. No writes. |

Suggested successful response for the supplied file:

```json
{
  "accounts_loaded": 15,
  "entries_received": 25,
  "entries_posted": 22,
  "drafts_skipped": 1,
  "voids_skipped": 2,
  "entries_rejected": 0,
  "errors": []
}
```

The counts must reconcile to entries_received. For partial success return
one diagnostic per rejected entry, with index, ID if available, code and
message. Use the existing `{error, message}` envelope for request failures.

| Status | Proposed code | Result |
| --- | --- | --- |
| 400 | INVALID_IMPORT | Unreadable JSON, invalid top-level shape, currency or chart |
| 409 | IMPORT_LOCKED | Another import or manual posting already committed |
| 422 | NO_VALID_POSTINGS | No posted entries accepted under the proposed policy |
| 500 | INTERNAL_ERROR | Unexpected failure, no live-state change |

## Frontend

- [ ] Add **Prepare historical data** beside the session notice in
  `frontend/index.html`. Start disabled until GET /accounts succeeds.
  Explain that initialization is available once, before the first post.
  Display the reason when disabled and announce changes accessibly.
- [ ] In `frontend/app.js`, replace the static catalog dependency with
  server metadata. Rebuild both selects and history labels after loading.
  Preserve number, name and type in each option. Exclude inactive accounts.
  Remove `accounts.js` only after updating the static asset test.
- [ ] Use a native single-file picker accepting .json. Show the selected
  filename and a confirmation that this replaces the initial chart for the
  session. Cancel without sending data. Clear the picker after each attempt
  so selecting the same corrected file triggers another change event.
- [ ] Read as text and send the original JSON body. Do not convert money
  through JavaScript Number. Disable import and manual submission during
  either write. Keep read operations available. Never retry a write
  automatically or unlock import based only on browser state.
- [ ] On success, show posted, skipped and rejected counts and any entry
  errors. Refresh account metadata, then history and the selected report.
  Offer a Q1 2026 date shortcut for the supplied example or let users set
  the range manually. Do not hardcode report totals or silently change dates.
- [ ] On 409 or a lost response, retrieve current eligibility and summary
  before allowing another attempt. Keep confirmation separate from refresh
  errors. On a failed import preserve existing data and show the error.
  Recheck eligibility on page reload and return to a tab.
- [ ] In history, render simple rows normally and an expandable table for
  compound entries with number, name, debit and credit. Show one journal ID
  once. Use textContent for filenames, uploaded names, memos and messages.
  Verify keyboard navigation, narrow screens and screen-reader status text.

## New tests and acceptance criteria

### P0 — Backend and financial correctness

1. **Fixture regression.** Load the README JSON unchanged via the API into
   a fresh app with the clock fixed after April 1, 2026. Assert 15 accounts,
   14 selectable accounts, 25 received, 22 posted, 3 skipped and 0 rejected.
   Of the posted entries, 20 fall in Q1. Confirm every posted ID appears once
   in the ledger, independent of visible history.
2. **Ordering.** Supply an out-of-order deposit that must precede an otherwise
   overdrawn withdrawal. Verify chronological replay and stable same-day order
   with a pair for which reversing the order changes acceptance.
3. **Atomicity.** Test one line, missing accounts, both sides positive,
   both zero, excess precision, mismatched totals, a late failing compound
   line and one-cent overdrafts. No partial balances or history rows.
   Follow a rejected entry with a valid one. Verify exact depletion works.
4. **Status and visibility.** Include JE-008 in January marketing expense
   even though 6300 is inactive. Reject direct UI API postings to 6300.
   Exclude void JE-009 and JE-025 and draft JE-019 from all financial effects.
   Include posted JE-010 once. Preserve JE-016's three lines and single ID.
5. **Session rules.** Reject reimport of the same or a different file after
   success, even from a second tab. Reject after a manual post. Allow after
   rejected manual input or a failed file. Verify a fresh app resets the gate.
   Race two imports and race import against a manual post. If manual wins,
   import returns 409. If import wins, validate the post against the new chart.
6. **Mixed workflow.** After import, post a valid manual entry using an
   uploaded account absent from the defaults. Verify unique IDs, balances,
   history and immediate P&L updates for the entry date only.
7. **Reconciliation.** Compare the four reports below against independent
   expected values. Sum monthly account rows, section totals and derived
   metrics to match Q1. Verify single-day reports, a period with no activity,
   and exclusion of JE-001 and JE-024 from Q1.

### Reference results for the README data

Calculated independently from posted lines using exact decimals. These
figures are test expectations only. The application must compute them.

| USD | January 2026 | February 2026 | March 2026 | Q1 2026 |
| --- | ---: | ---: | ---: | ---: |
| Revenue | 13,450.75 | 8,549.75 | 15,850.00 | 37,850.50 |
| Cost of goods sold | 4,980.30 | 3,280.00 | 6,012.45 | 14,272.75 |
| Gross profit | 8,470.45 | 5,269.75 | 9,837.55 | 23,577.75 |
| Operating expenses | 30,000.10 | 18,500.00 | 19,599.97 | 68,100.07 |
| Operating income | -21,529.65 | -13,230.25 | -9,762.42 | -44,522.32 |
| Other income | 0.00 | 0.00 | 42.18 | 42.18 |
| Net income | -21,529.65 | -13,230.25 | -9,720.24 | **-44,480.14** |

Q1 revenue includes product sales 35,650.75, subscription revenue 3,000.00
and returns of -800.25. Q1 expenses include salaries 55,500.00, rent
9,000.00, software 1,099.97 and inactive marketing 2,500.10.
After all posted entries Cash should be 47,992.93, with a minimum of
47,950.75 during replay. Inventory should end at 85,727.25.

### P1 — Validation, browser tests and regression checks

- [ ] Add `tests/test_historical_loader.py` and `tests/test_import_api.py`.
  Cover invalid UTF-8, corrupted JSON, duplicate IDs and account numbers,
  invalid dates, unknown statuses, unsupported currencies, incompatible
  subtypes, empty imports and summary count reconciliation. Simulate an
  unexpected error after several staged postings and verify rollback.
- [ ] Extend `tests/test_ui.py` with Playwright file selection, cancel,
  retry after invalid content, duplicate clicks, refresh after success,
  stale-tab conflict, disconnected response and failed metadata refresh.
  Verify the imported chart replaces defaults, inactive accounts stay hidden
  and a historical compound entry expands safely. Run the Q1 report and
  check the displayed loss of ($44,480.14).
- [ ] Retain all existing manual-entry and precision tests. Run
  `python -m pytest -q --ignore=tests/test_ui.py` and then
  `python -m pytest -q tests/test_ui.py` with Chromium installed.
  Confirm normal operations finish within five seconds on the sample.
- [ ] Document file selection and running commands in the root README.
  Record assumptions, independently verified Q1 results and limitations
  in NOTES.md. Call out that the evaluator must initialize the file before
  querying historical periods. Confirm this manual step fits the brief.
