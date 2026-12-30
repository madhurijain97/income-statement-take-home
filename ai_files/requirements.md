Functional requirements
=======================

Scope
-----
The single-user website supports creating journal entries, viewing posted
entries and viewing a profit and loss (P&L) statement. Data must persist
across application restarts.

Accounts
--------
- Each predefined account has a unique ID, name, type, active or inactive
  status and an opening balance of $100,000.00.
- Supported types are Asset, Liability, Equity, Revenue and Expense.
- Users cannot create, edit, delete, activate or deactivate accounts.
- Any combination of account types is allowed, including two accounts of
  the same type. The two account IDs must be different.
- No account balance may fall below zero. A zero balance is allowed.

Create a journal entry
----------------------
- Accept one entry at a time. Require a From account, a To account and one
  USD amount. The description is optional.
- Assign a unique transaction ID and use the current date. Reject past
  and future dates.
- Generate exactly two lines, one debit and one credit for the same amount.
  Each account appears once. No line may contain both a debit and a credit.
- Allow identical submissions as separate transactions. Process entries
  in submission order using the balances after the last successful entry.
- Posted entries cannot be edited or deleted.

Validation and posting
----------------------
- Reject missing required fields, invalid dates, nonexistent or inactive
  accounts, and identical From and To account IDs.
- Require a positive numeric USD amount with at most two decimal places.
  Reject excess decimal places without rounding.
- Debits increase Asset and Expense balances and decrease Liability,
  Equity and Revenue balances. Credits have the opposite effect.
- Reject the entire entry if either line is invalid, the line count is
  incorrect, debits and credits differ or either balance would go negative.
- Save the entry and both balance changes together or make no changes.
  On rejection, display and log the error, then allow the next submission.

View journal entries
--------------------
- Show successful entries newest first, reversing submission order for
  entries on the same date. Exclude rejected entries and entries involving
  inactive accounts.
- Show transaction ID, date, From account, To account, amount and description.

Profit and loss
---------------
- Provide a view-only P&L statement. Reject future reporting dates.
- Calculate net profit or loss as total revenue minus total expenses.
  Exclude Asset, Liability and Equity accounts from the calculation.
- Do not provide individual account balances or an all-accounts balance view.

Assumptions and exclusions
--------------------------
- Assume journal entries are semantically correct and arithmetic stays
  within integer limits.
- Taxes, global accounting equation validation, audit history and other
  financial statements are outside the MVP.

Non-functional requirements
===========================

- **Latency** — Each user operation should complete in under 5 seconds
  during normal single-user operation with a small dataset.
- **Capacity** — Assume the dataset fits in memory. Scaling to large
  datasets or multiple application instances is outside the MVP.
- **Consistency** — Prioritize consistency over availability. After a
  successful posting, subsequent journal and P&L queries must reflect
  the committed entry where applicable. If the system cannot guarantee
  consistent results, it must return an error.
- **Durability** — Persist each journal entry before reporting success.
  Committed entries must survive application crashes and restarts.
  A local file is sufficient. A database is optional.
- **Availability** — Run a single application instance. Temporary downtime
  is acceptable. Uptime SLAs and automatic failover are outside the MVP.
- **Access control** — Only authorized users should be able to sign in.
  Implementing authentication and authorization is outside the MVP.
