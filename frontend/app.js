// Element ID → matching DOM element, or null if missing.
const byId = (id) => document.getElementById(id);
const from = byId("from");
const to = byId("to");
const amount = byId("amount");
const start = byId("start");
const end = byId("end");
const accountsByNumber = new Map();

// Local clock → today in YYYY-MM-DD format, also shown as the posting date and report limit.
function updateToday() {
  const now = new Date();
  // Month or day number → two-digit text for a local calendar date.
  const pad = (value) => String(value).padStart(2, "0");
  const today = [now.getFullYear(), pad(now.getMonth() + 1), pad(now.getDate())].join("-");
  start.max = today;
  end.max = today;
  byId("today").dateTime = today;
  byId("today").textContent = today;
  return today;
}

// Element ID, message and error flag → updated status text and styling.
function status(id, message, error = false) {
  byId(id).textContent = message;
  byId(id).classList.toggle("error", error);
}

// Invalid field, status area and message → inline error with focus on the field.
function invalid(field, area, message) {
  status(area, message, true);
  field.focus();
}

class ApiError extends Error {}

// URL and fetch options → parsed JSON, or an ApiError for a rejected request.
async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    throw new ApiError(data.message || "Request failed.");
  }
  return data;
}

// Decimal string → USD display text with commas and parentheses for losses.
function usd(value) {
  const [whole, fraction] = value.replace(/^-/, "").split(".");
  const dollars = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const formatted = "$" + dollars + "." + fraction;
  return value.startsWith("-") ? "(" + formatted + ")" : formatted;
}

// Cell values, row style and amount column → a table row with right-aligned money.
function row(values, className, moneyIndex) {
  const tr = document.createElement("tr");
  tr.className = className;
  values.forEach((text, index) => {
    const cell = document.createElement(index === 0 ? "th" : "td");
    if (index === 0) cell.scope = "row";
    if (index === moneyIndex) cell.className = "money";
    cell.textContent = text;
    tr.append(cell);
  });
  return tr;
}

// Income statement
const statementOrder = [
  ["revenue", "Revenue"],
  ["cost_of_goods_sold", "Cost of goods sold"],
  ["gross_profit", "Gross profit"],
  ["operating_expenses", "Operating expenses"],
  ["operating_income", "Operating income"],
  ["other_income", "Other income"],
  ["net_income", "Net income"],
];

// Report data → account rows, subtotals, net income and period label.
function showStatement(data) {
  const rows = [];
  let hasActivity = false;
  for (const [key, label] of statementOrder) {
    const section = data[key];
    if (typeof section === "string") {
      const metric = row([label, usd(section)], "metric", 1);
      if (key === "net_income") {
        metric.classList.add("net");
        metric.lastElementChild.id = "net-income";
      }
      rows.push(metric);
    } else {
      rows.push(row([label, usd(section.total)], "subtotal", 1));
      for (const account of section.accounts) {
        hasActivity = true;
        const title = account.account_number + " · " + account.name;
        rows.push(row([title, usd(account.amount)], "detail", 1));
      }
    }
  }
  byId("statement").replaceChildren(...rows);
  byId("report-period").textContent = data.start + " – " + data.end;
  status("report-status", hasActivity ? "" : "No activity for this period.");
}

// Ignore late responses when the user requests a newer period.
let reportVersion = 0;
let requestedPeriod;

// Date range → latest report on screen, or an error with a retry option.
async function loadReport(period) {
  requestedPeriod = period;
  const version = ++reportVersion;
  byId("retry-report").hidden = true;
  status("report-status", "Loading report…");
  try {
    const data = await request("/income-statement?" + new URLSearchParams(period));
    if (version === reportVersion) showStatement(data);
  } catch (error) {
    if (version !== reportVersion) return;
    const reason = error instanceof ApiError ? error.message : "Report unavailable.";
    const stale = byId("statement").childElementCount ? " Showing previous results." : "";
    status("report-status", reason + stale, true);
    byId("retry-report").hidden = false;
  }
}

// Date inputs and optional submit event → a report request or a validation message.
function runReport(event) {
  event?.preventDefault();
  const today = updateToday();
  // An invalid new submission must not be overwritten by an older response.
  reportVersion++;
  byId("retry-report").hidden = true;
  if (!start.value || start.value > today) {
    return invalid(start, "report-status", "Choose a start date no later than today.");
  }
  if (!end.value || end.value > today) {
    return invalid(end, "report-status", "Choose an end date no later than today.");
  }
  if (start.value > end.value) {
    return invalid(start, "report-status", "The start date must be on or before the end date.");
  }
  loadReport({ start: start.value, end: end.value });
}

// Journal history
let historyVersion = 0;

// Current session → refreshed journal rows or a message if history is unavailable.
async function loadHistory() {
  const version = ++historyVersion;
  status("history-status", "Loading entries…");
  try {
    const { transactions } = await request("/transactions");
    if (version !== historyVersion) return;
    const rows = transactions.map(historyRow);
    byId("history-rows").replaceChildren(...rows);
    status("history-status", rows.length ? "" : "No entries in this session.");
  } catch {
    if (version === historyVersion) {
      status(
        "history-status",
        "History unavailable. Refresh history before relying on these results.",
        true,
      );
    }
  }
}

// Account number → number and name, falling back to the number alone.
function accountLabel(number) {
  const account = accountsByNumber.get(number);
  return account ? number + " · " + account.name : number;
}

// Account types across all lines → Balance sheet, P&L, both or Unknown.
function statementImpact(entry) {
  const numbers = entry.lines
    ? entry.lines.map(line => line.account)
    : [entry.from_account, entry.to_account];
  const types = numbers.map(number => accountsByNumber.get(number)?.type);
  if (types.includes(undefined)) return "Unknown";

  const balanceSheet = types.some(type => ["asset", "liability", "equity"].includes(type));
  const profitAndLoss = types.some(type => ["revenue", "expense"].includes(type));
  if (balanceSheet && profitAndLoss) return "Balance sheet + P&L";
  return balanceSheet ? "Balance sheet" : "P&L";
}

// Posted entry → journal row with expandable details for compound postings.
function historyRow(entry) {
  const compound = Array.isArray(entry.lines);
  const tr = row(
    [
      entry.id,
      entry.date,
      compound ? "" : accountLabel(entry.from_account),
      compound ? "" : accountLabel(entry.to_account),
      usd(entry.amount),
      statementImpact(entry),
      entry.description,
    ],
    "",
    4,
  );
  tr.cells[5].className = "statement-impact";
  if (!compound) return tr;

  // The line breakdown spans the credit and debit columns.
  tr.cells[2].colSpan = 2;
  tr.cells[2].append(lineDetails(entry.lines));
  tr.cells[3].remove();
  return tr;
}

// Journal lines → expandable table of accounts, debits and credits.
function lineDetails(lines) {
  const details = byId("line-details").content.firstElementChild.cloneNode(true);
  details.querySelector("summary").textContent = "View " + lines.length + " journal lines";
  const tbody = details.querySelector("tbody");
  for (const line of lines) {
    const detail = row([accountLabel(line.account), usd(line.debit), usd(line.credit)], "", 1);
    detail.lastElementChild.className = "money";
    tbody.append(detail);
  }
  return details;
}

// Manual posting
// Form fields → transaction payload, or an inline error and no payload.
function readEntry() {
  if (!from.value) return invalid(from, "entry-status", "Choose the account to credit.");
  if (!to.value) return invalid(to, "entry-status", "Choose the account to debit.");
  if (from.value === to.value) {
    return invalid(to, "entry-status", "Choose two different accounts.");
  }
  const value = amount.value.trim();
  if (!/^[0-9]+(?:[.][0-9]{1,2})?$/.test(value) || !/[1-9]/.test(value)) {
    return invalid(
      amount,
      "entry-status",
      "Enter a positive amount with up to two decimal places.",
    );
  }
  return {
    from_account: from.value,
    to_account: to.value,
    amount: value,
    description: byId("description").value.trim(),
  };
}

// Form submission → posted entry and refreshed views, or an error with inputs preserved.
async function postEntry(event) {
  event.preventDefault();
  const form = event.currentTarget;
  if (byId("post").disabled) return;
  updateToday();
  const body = readEntry();
  if (!body) return;

  setWriting(true);
  status("entry-status", "Posting…");
  let entry;
  try {
    entry = await request("/transactions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!entry.id || !entry.date) throw new Error("Missing confirmation");
    canImport = false;
    showAvailability();
  } catch (error) {
    status(
      "entry-status",
      error instanceof ApiError
        ? error.message
        : "Posting could not be confirmed. Check history before submitting again.",
      true,
    );
    if (!(error instanceof ApiError)) await refreshSession();
    return;
  } finally {
    setWriting(false);
  }
  form.reset();
  status("entry-status", "Posted " + entry.id + ".");
  loadHistory();
  if (requestedPeriod && requestedPeriod.start <= entry.date && entry.date <= requestedPeriod.end) {
    loadReport(requestedPeriod);
  }
}

// Session and historical import
const prepare = byId("prepare");
const picker = byId("ledger-file");
const confirmation = byId("confirmation");
let ready = false;
let canImport = false;
let writing = false;
let selectedFile = null;
let lastImport = null;
let sessionVersion = 0;

// Session permissions, file selection and write state → enabled or disabled buttons.
function updateControls() {
  const busy = !ready || writing;
  const choosingFile = selectedFile !== null;
  prepare.disabled = busy || choosingFile || !canImport;
  byId("post").disabled = busy || choosingFile;
  byId("confirm-import").disabled = busy || !canImport || !choosingFile;
  byId("cancel-import").disabled = writing;
}

// Write-in-progress flag → updated controls and protection against stale session responses.
function setWriting(value) {
  writing = value;
  if (writing) sessionVersion++; // Discard any pre-write metadata still in flight.
  updateControls();
}

// Current file selection → empty picker, hidden confirmation and updated controls.
function clearSelection() {
  picker.value = "";
  selectedFile = null;
  confirmation.hidden = true;
  updateControls();
}

// Import result → posting counts and a list of rejected entries with reasons.
function renderSummary(summary) {
  const skipped = summary.drafts_skipped + summary.voids_skipped;
  const rejected = summary.entries_rejected;
  const counts = [summary.entries_posted + " posted", skipped + " skipped", rejected + " rejected"];
  const warning = rejected ? " Reports exclude rejected entries." : "";
  status("import-status", counts.join(" · ") + "." + warning, rejected > 0);

  const list = byId("error-list");
  list.replaceChildren();
  for (const error of summary.errors) {
    const item = document.createElement("li");
    const name = error.id || "Entry " + (error.index + 1);
    item.textContent = name + " — " + error.message;
    list.append(item);
  }
  byId("rejections").hidden = !rejected;
}

// Selected account and posting side → direction of the account balance change.
function showBalanceImpact(select) {
  const account = accountsByNumber.get(select.value);
  const hint = byId(select.id + "-impact");
  if (!account) {
    hint.textContent = "";
    hint.classList.remove("decrease");
    return;
  }
  const debitIncreases = account.type === "asset" || account.type === "expense";
  const increases = select === to ? debitIncreases : !debitIncreases;
  hint.textContent = increases ? "↑ Increase" : "↓ Decrease";
  hint.classList.toggle("decrease", !increases);
}

// Active accounts → refreshed labels and dropdowns that preserve valid selections.
function populateAccounts(accounts) {
  accountsByNumber.clear();
  for (const account of accounts) accountsByNumber.set(account.number, account);
  for (const select of [from, to]) {
    const previous = select.value;
    const placeholder = new Option("Select account", "", true, true);
    placeholder.disabled = true;
    select.replaceChildren(placeholder);
    for (const account of accounts) {
      const type = account.type[0].toUpperCase() + account.type.slice(1);
      select.add(new Option(accountLabel(account.number) + " (" + type + ")", account.number));
    }
    if (accountsByNumber.has(previous)) select.value = previous;
    showBalanceImpact(select);
  }
}

// Import eligibility and previous import → explanation beside the upload button.
function showAvailability() {
  const message = byId("availability");
  if (canImport) {
    message.textContent = "Load a JSON file once, before posting your first entry.";
  } else if (lastImport) {
    message.textContent = "Historical data loaded for this session.";
  } else {
    message.textContent = "Import closed after the first manual posting.";
  }
}

// Account metadata → updated dropdowns, company name, import controls and summary.
function showSession(data) {
  populateAccounts(data.accounts);
  ready = true;
  canImport = data.can_import;
  lastImport = data.last_import;
  if (!canImport) clearSelection();
  byId("company").textContent = data.company || "Journal setup";
  showAvailability();
  byId("visibility").hidden = !lastImport;
  byId("quarter").hidden = !lastImport || updateToday() < "2026-03-31";
  if (lastImport) {
    renderSummary(lastImport);
  } else {
    byId("rejections").hidden = true;
    if (!byId("import-status").classList.contains("error")) status("import-status", "");
  }
}

// Server session → refreshed account options, history and report, or a retry prompt.
async function refreshSession() {
  const version = ++sessionVersion;
  try {
    const data = await request("/accounts");
    if (version !== sessionVersion) return;
    showSession(data);
    byId("metadata-error").textContent = "";
    byId("retry-accounts").hidden = true;
    updateControls();
    loadHistory();
    loadReport(requestedPeriod);
  } catch {
    if (version !== sessionVersion) return;
    ready = false;
    byId("metadata-error").textContent = "Cannot refresh session. Displayed data may be stale.";
    byId("retry-accounts").hidden = false;
    updateControls();
  }
}

// Confirmed JSON file → import outcome and refreshed session, even after a lost response.
async function importHistory() {
  if (!selectedFile || writing || !canImport || !ready) return;
  setWriting(true);
  status("import-status", "Loading historical data…");
  try {
    const summary = await request("/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: selectedFile,
    });
    canImport = false;
    renderSummary(summary);
    byId("entry").reset();
  } catch (error) {
    status(
      "import-status",
      error instanceof ApiError
        ? error.message
        : "Upload could not be confirmed. Check session status before retrying.",
      true,
    );
  } finally {
    clearSelection();
    await refreshSession();
    setWriting(false);
  }
}

// Page events
// Prepare button click → native file picker.
prepare.addEventListener("click", () => picker.click());
// File selection → filename and confirmation controls.
picker.addEventListener("change", () => {
  if (!canImport || writing || !picker.files.length) return;
  selectedFile = picker.files[0];
  byId("filename").textContent = selectedFile.name;
  confirmation.hidden = false;
  updateControls();
  byId("confirm-import").focus();
});
// Cancel click → cleared selection and focus back on Prepare.
byId("cancel-import").addEventListener("click", () => {
  clearSelection();
  prepare.focus();
});
byId("confirm-import").addEventListener("click", importHistory);
byId("retry-accounts").addEventListener("click", refreshSession);
// Quarter shortcut → January through March 2026 in the date fields and report.
byId("quarter").addEventListener("click", () => {
  start.value = "2026-01-01";
  end.value = "2026-03-31";
  runReport();
});
// Tab becomes visible → refresh the session unless a write is in progress.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && !writing) refreshSession();
});
for (const select of [from, to]) {
  select.addEventListener("change", () => showBalanceImpact(select));
}
byId("entry").addEventListener("reset", () => {
  byId("from-impact").textContent = "";
  byId("to-impact").textContent = "";
});
byId("entry").addEventListener("submit", postEntry);
byId("range").addEventListener("submit", runReport);
// Retry click → repeat the last report request.
byId("retry-report").addEventListener("click", () => loadReport(requestedPeriod));
byId("refresh-history").addEventListener("click", loadHistory);
const today = updateToday();
start.value = today;
end.value = today;
requestedPeriod = { start: start.value, end: end.value };
refreshSession();
