# Entities: Behavior and State

## Account

An account maintains its current balance and applies the accounting rules for its type.

**State**

| Field | Meaning |
| --- | --- |
| `account_number` | Unique account identifier |
| `name` | Display name |
| `type` | Asset, liability, equity, revenue or expense |
| `subtype` | Determines where the account appears on the income statement |
| `is_active` | Whether the account accepts new postings |
| `balance` | Current balance in integer USD cents, initialized to $100,000.00 |

**Behavior**

- `canDebit(amount)` and `canCredit(amount)` check whether the account is active and the proposed posting would keep its balance at or above zero.
- `debit(amount)` increases assets and expenses and decreases liabilities, equity and revenue.
- `credit(amount)` decreases assets and expenses and increases liabilities, equity and revenue.

## Transaction

A transaction records one immutable posting between two distinct accounts.

**State**

| Field | Meaning |
| --- | --- |
| `id` | Unique transaction identifier |
| `date` | Accounting date, set to today for UI submissions |
| `from_account` | Account number to credit |
| `to_account` | Account number to debit |
| `amount` | Positive amount in integer USD cents |
| `description` | Optional memo |

**Behavior**

- `validate()` checks required fields, a positive amount and distinct account numbers.
- `getJournalLines()` produces a credit to `from_account` and an equal debit to `to_account`. These temporary lines need no separate storage.

## TransactionService

The API delegates transaction creation and history requests to this service. It coordinates both accounts and persists the result.

**State**

- `accounts` maps account numbers to Account objects.
- `transactions` holds posted transactions in submission order.

**Behavior**

| Method | Responsibility |
| --- | --- |
| `createTransaction(input)` | Validate UI input, reject amounts with more than two decimal places, assign an ID and today's date, then call `processTransaction()`. |
| `processTransaction(transaction)` | Validate the transaction, look up both accounts and check both postings before applying either. Commit both balance changes and the transaction together. |
| `getTransactions()` | Return visible posted transactions newest first, excluding entries involving inactive accounts. |
| `parseJson(data)` | Convert supplied journal entries into transactions for initial import. Preserve historical dates and include only posted entries. |
| `save()` | Write the complete update to durable storage before reporting success. |
| `load()` | Restore saved state at startup without importing the same entries again. |

If validation or persistence fails, leave the prior state intact, log the error and return an error to the UI.

### Historical import

The supplied JSON records past activity. Preserve posted activity even if an account is inactive today. Current-date and active-account checks apply to new UI submissions.

For a compound entry such as `JE-016`, the parser creates two transactions with distinct IDs. Both retain the original entry ID for grouping and are processed together. This keeps the UI and API unchanged.

## ProfitAndLoss

One class calculates and holds the report for a single request. It reads posted activity for the inclusive date range. Opening balances and current account balances do not contribute to the report.

**State**

- `start_date` and `end_date` define the reporting period.
- `revenue`, `cost_of_goods_sold`, `operating_expenses` and `other_income` contain per-account amounts and section subtotals.
- `gross_profit`, `operating_income` and `net_income` hold calculated totals.

**Behavior**

- `validateDateRange()` rejects invalid dates, future dates and a start date after the end date.
- `aggregateByAccount()` sums credits minus debits for revenue and debits minus credits for expenses. It groups accounts by subtype and excludes balance-sheet accounts.
- `calculateTotals()` subtracts cost of goods sold from revenue to get gross profit, subtracts operating expenses to get operating income, then adds other income to get net income.
- `generate(accounts, transactions)` validates the dates, aggregates activity, calculates totals and returns the report without persisting it.

## API

| UI action | Route | Backend call |
| --- | --- | --- |
| Create a transaction | `POST /transactions` | `TransactionService.createTransaction(input)` |
| View journal history | `GET /transactions` | `TransactionService.getTransactions()` |
| View the P&L | `GET /income-statement?start=YYYY-MM-DD&end=YYYY-MM-DD` | `ProfitAndLoss.generate(accounts, transactions)` for the requested dates |

The API entry point initializes the service and defines the routes. Startup JSON import is internal and requires no public endpoint.

At startup, load persisted state if available. Otherwise initialize from the supplied JSON.

### Conventions

Use HTTP with JSON bodies and `YYYY-MM-DD` dates. USD amounts are decimal strings with at most two decimal places on input and exactly two on output. The backend stores integer cents.

### POST /transactions

Submit one transaction. Both account numbers and the amount are required. The description is optional. The backend assigns the ID and current date, validates both postings and persists the transaction and balances before returning success.

**Example request**

```json
{
  "from_account": "1000",
  "to_account": "6100",
  "amount": "500.00",
  "description": "Office rent"
}
```

**201 Created**

```json
{
  "id": "TXN-001",
  "date": "2026-12-28",
  "from_account": "1000",
  "to_account": "6100",
  "amount": "500.00",
  "description": "Office rent"
}
```

### GET /transactions

Return posted journal history, newest first. Within a day, the last submission appears first. Exclude rejected transactions and entries involving inactive accounts. An empty history returns an empty array under `transactions`.

**200 OK**

```json
{
  "transactions": [
    {
      "id": "TXN-001",
      "date": "2026-12-28",
      "from_account": "1000",
      "to_account": "6100",
      "amount": "500.00",
      "description": "Office rent"
    }
  ]
}
```

### GET /income-statement

Both `start` and `end` are required and inclusive. Reject invalid or future dates and ranges where the start follows the end. The backend calculates all account amounts, subtotals and profit figures for the UI to display.

Example request: `GET /income-statement?start=2026-01-01&end=2026-03-31`

**200 OK** (illustrative figures)

```json
{
  "start": "2026-01-01",
  "end": "2026-03-31",
  "revenue": {
    "accounts": [
      {
        "account_number": "4000",
        "name": "Product Sales",
        "amount": "5000.00"
      }
    ],
    "total": "5000.00"
  },
  "cost_of_goods_sold": {
    "accounts": [],
    "total": "0.00"
  },
  "gross_profit": "5000.00",
  "operating_expenses": {
    "accounts": [],
    "total": "0.00"
  },
  "operating_income": "5000.00",
  "other_income": {
    "accounts": [],
    "total": "0.00"
  },
  "net_income": "5000.00"
}
```

### Error responses

All endpoints return an error code and a human-readable message on failure.

```json
{
  "error": "INSUFFICIENT_BALANCE",
  "message": "Transaction would result in a negative account balance."
}
```

| HTTP status | When to use it |
| --- | --- |
| 400 Bad Request | Missing fields, invalid amounts or invalid date ranges |
| 404 Not Found | Unknown account number |
| 422 Unprocessable Entity | Inactive account, identical accounts or insufficient balance |
| 500 Internal Server Error | Unexpected processing or persistence failure |

### Out of scope

- `GET /accounts` and `GET /accounts/{id}` — The UI hardcodes the small list of account numbers, names, types and subtypes. The backend validates every selection. A larger list would warrant a lookup API.
- Individual transaction retrieval, updates and deletion — History supplies the transaction details and posted entries are immutable.
- Login and public import endpoints — Authentication is deferred and import runs at startup.
- Pagination, history filters, search and API versioning.
