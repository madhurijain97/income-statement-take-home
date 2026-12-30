# Behavior and flow

The UI is the only entry point for new transactions. The backend runs as a
single instance and keeps accounts and posted transactions in memory.
**Restarting the application clears all transactions and resets all balances.**

## Startup

1. `TransactionService.initialize()` loads the predefined accounts into a map
   keyed by account number.
2. Set each account's balance to $100,000.00 (10,000,000 cents).
3. Create an empty transaction list in submission order.
4. Start serving the three API routes.

The UI uses a predefined account list for its dropdowns. The backend checks
each selection against its own account data.

## Create a transaction — POST /transactions

### UI

1. Show From and To account dropdowns, an amount field and an optional
   description. The transaction date is today and cannot be edited.
2. Require two distinct accounts and a positive USD amount with at most two
   decimal places. Show validation errors without submitting the form.
3. Send the account numbers, amount as a decimal string and optional
   description. Disable Submit until the request finishes. The form waits
   for the result while the rest of the UI remains responsive.
4. On success, show confirmation, reset the form and refresh any visible
   journal history. On failure, show the error and keep the entered values.
   Re-enable Submit in either case.

### Backend

1. `TransactionService.createTransaction(input)` independently validates the
   required fields, distinct account numbers and amount. Reject excess
   precision without rounding. Convert the amount to integer cents and
   assign a unique ID and today's date.
2. `processTransaction(transaction)` processes submissions one at a time in
   receipt order. Look up both accounts and reject missing or inactive ones.
3. Generate two equal journal lines. Credit the From account and debit the
   To account. Apply the account type rules to calculate both proposed
   balances before changing either account.
4. Reject the transaction if either balance would fall below zero. A balance
   of exactly zero is valid.
5. Commit both balances and append the immutable transaction as one in-memory
   operation. Readers must never see a partial update.
6. Return `201 Created` with the transaction only after processing completes.
   On failure, leave both balances and history unchanged, log the error and
   return the appropriate [API error](entities.md#error-responses).

Identical submissions are valid separate transactions. Disabling Submit
prevents accidental double-clicks during a pending request.

## View journal history — GET /transactions

1. When the user opens journal history, the UI calls `GET /transactions`
   without date parameters.
2. `TransactionService.getTransactions()` returns all visible posted entries
   since startup, excluding entries involving inactive accounts. Sort newest
   first, using reverse submission order for entries on the same date.
3. Return `200 OK` with a `transactions` array. Display the ID, date, From and
   To accounts, amount and description. Show an empty state for an empty array.

This read-only request requires no filtering controls or pagination.

## Generate a P&L — GET /income-statement

1. The user selects a start and end date. The UI and backend both require
   valid dates, with start on or before end and neither date in the future.
2. The UI requests `GET /income-statement?start=YYYY-MM-DD&end=YYYY-MM-DD`.
3. `ProfitAndLoss.generate(accounts, transactions)` selects posted entries
   within the inclusive date range from the current session.
4. For each journal line, calculate revenue as credits minus debits and
   expenses as debits minus credits. Group activity by account and then by
   subtype. Exclude balance-sheet accounts and opening balances.
5. Calculate gross profit as revenue less cost of goods sold, operating
   income as gross profit less operating expenses, and net income as
   operating income plus other income.
6. Return `200 OK` with account amounts, section subtotals and calculated
   totals. Show zero totals when there is no activity. The UI renders the
   returned statement.

This read-only request recalculates the report each time. It never changes
account balances or journal history.

## Deferred work

Historical JSON import, durable storage and recovery after restart are
deferred. This version does not read or write `ledger.json`. Durability
remains a future requirement. The import and persistence steps described
in [entities.md](entities.md) do not run in this version.
