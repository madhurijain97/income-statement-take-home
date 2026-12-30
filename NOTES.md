# Daybook project notes

**Q1 2026 net income was −$44,480.14** (January 1 through March 31).
Interest income of $42.18 reduced the operating loss of $44,522.32.

## Decisions and assumptions

- **Dates and status.** Include both dates and count only posted entries. Of 25 supplied entries, 22 were posted and 20 fell in Q1. I excluded one draft and two voids.
- **Historical import.** Process entries by date, keeping file order on ties. Check that debits equal credits across all lines, including split entries.
- **Inactive accounts.** Block new postings but keep historical activity. The $2,500.10 Marketing expense still counts in Q1.
- **Accounting.** Group revenue and expenses by account subtype. Revenue is credits minus debits. Expenses are debits minus credits. This lets returns reduce sales and vendor credits reduce expenses.
- **Money.** Use USD decimal strings in the API and integer cents for exact arithmetic.
- **Reporting.** Calculate each statement from journal lines in the selected period. Exclude balance sheet accounts and opening balances.

## How I checked the numbers

- Reconciled January, February and March to Q1 by account and subtotal.
- Compared the API with a separate calculation using Python’s `Decimal` on the original data. All account amounts and totals matched across 1,081 date ranges.

## How I used AI

I planned the rules and test cases before coding. AI helped explain debits and credits, suggested Playwright, wrote code and tests, and ran scenarios to check the results.

I pushed back when AI suggested allowing negative balances to accommodate the sample ledger. I wanted this app to reject overdrafts. With my initial $20,000 opening balance, Cash would have fallen to −$32,049.25. I kept the rule and used a synthetic $100,000 per account for balance checks only.

## With more time

- Replace the synthetic balances with actual opening balances per account.
- Save postings in SQLite so the ledger survives restarts.
- Let users trace each report total to the journal lines behind it.

See the [Daybook Project Guide](https://htmlpreview.github.io/?https://github.com/madhurijain97/income-statement-take-home/blob/main/ai_files/daybook-guide.html) for requirements, API examples, flow diagrams and technical decisions.

## Screenshots

<details>
<summary>Initial page</summary>

![Empty income statement and journal history](images/initial_page.png)

</details>

<details>
<summary>Manual user input</summary>

![Income statement and journal history after two manual entries](images/manual_input.png)

</details>

<details>
<summary>Load historical data</summary>

![Q1 2026 income statement after loading the historical ledger](images/ledger.png)

</details>
