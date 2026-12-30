import json
import logging
from datetime import date
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .errors import LedgerError
from .profit_and_loss import ProfitAndLoss
from .transaction import parse_amount
from .transaction_service import TransactionService

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
logger = logging.getLogger("uvicorn.error.daybook")


class TransactionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    from_account: str = Field(min_length=1)
    to_account: str = Field(min_length=1)
    amount: str
    description: str = ""


def log_transaction_fields(body: dict) -> None:
    # Submitted fields → one JSON log line containing only recognized scalar values.
    # Example: {"amount": "2.50", "extra": 1} → log only {"amount": "2.50"}.
    fields = {
        name: body[name]
        for name in TransactionInput.model_fields
        if name in body and not isinstance(body[name], (dict, list))
    }
    logger.info("POST /transactions fields=%s", json.dumps(fields))


def create_app(today: Callable[[], date] = date.today) -> FastAPI:
    # Date provider → FastAPI app with its own in-memory ledger.
    # Example: create_app(lambda: date(2026, 3, 31)) → app that dates new postings March 31.
    app = FastAPI(title="Income statement")
    service = TransactionService(today)
    app.state.service = service

    @app.exception_handler(LedgerError)
    async def reject(request: Request, exc: LedgerError):
        # Request and ledger error → logged rejection and JSON error with the matching HTTP status.
        # Example: POST /transactions with matching accounts → HTTP 422 with error SAME_ACCOUNT.
        logger.warning("%s rejected: %s", request.url.path, exc.code)
        return JSONResponse({"error": exc.code, "message": str(exc)}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        # Request validation failure → a 400 response for invalid dates or transaction fields.
        # Example: GET /income-statement without dates → HTTP 400 with error INVALID_DATE_RANGE.
        if request.url.path == "/transactions" and isinstance(exc.body, dict):
            log_transaction_fields(exc.body)
        if request.url.path == "/income-statement":
            error = LedgerError("INVALID_DATE_RANGE", "Provide start and end dates.", 400)
        else:
            error = LedgerError("INVALID_INPUT", "Check accounts, amount and request fields.", 400)
        return await reject(request, error)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        # Unexpected exception → server log and a generic 500 response without private details.
        # Example: RuntimeError during posting → HTTP 500 with error INTERNAL_ERROR.
        logger.error("Unexpected %s at %s", type(exc).__name__, request.url.path)
        return JSONResponse(
            {"error": "INTERNAL_ERROR", "message": "Unable to complete the request."},
            status_code=500,
        )

    @app.get("/accounts")
    async def get_accounts(response: Response):
        # Current ledger → active account details, company, import eligibility and last import summary.
        # Example: GET /accounts on startup → 14 active accounts and can_import=true.
        response.headers["Cache-Control"] = "no-store"
        ledger = service.snapshot
        return {
            "company": ledger.company,
            "currency": "USD",
            "can_import": ledger.can_import,
            "last_import": ledger.summary,
            "accounts": [
                {
                    "number": account.number,
                    "name": account.name,
                    "type": account.type,
                    "subtype": account.subtype,
                }
                for account in ledger.accounts.values()
                if account.is_active
            ],
        }

    @app.post("/import")
    async def import_history(request: Request):
        # Uploaded JSON body → initialized session and import counts with any rejected entries.
        # Example: POST /import with one valid posting and one void → entries_posted=1, voids_skipped=1.
        raw = await request.body()
        summary = await service.import_history(raw)
        logger.info(
            "POST /import accounts=%d received=%d posted=%d drafts=%d voids=%d rejected=%d",
            summary.accounts_loaded,
            summary.entries_received,
            summary.entries_posted,
            summary.drafts_skipped,
            summary.voids_skipped,
            summary.entries_rejected,
        )
        return summary

    @app.post("/transactions", status_code=201)
    async def post_transaction(body: TransactionInput):
        # Validated form data → a posted transaction with a server-assigned ID and date.
        # Example: First post with credit 1000, debit 6100 and "2.50" → HTTP 201 with ID TXN-000001.
        log_transaction_fields(body.model_dump(exclude_unset=True))
        return await service.create_transaction(
            source=body.from_account,
            target=body.to_account,
            cents=parse_amount(body.amount),
            description=body.description,
        )

    @app.get("/transactions")
    async def get_transactions(response: Response):
        # Current ledger → visible journal entries, newest first.
        # Example: GET /transactions on startup → {"transactions": []}.
        response.headers["Cache-Control"] = "no-store"
        entries = service.snapshot.visible_transactions()
        return {"transactions": [entry.as_dict() for entry in entries]}

    @app.get("/income-statement")
    async def income_statement(start: str, end: str, response: Response):
        # Inclusive start and end dates → account activity, section totals and net income.
        # Example: March 2026 with only $2.50 of rent → net_income="-2.50".
        response.headers["Cache-Control"] = "no-store"
        return ProfitAndLoss(start, end, today()).generate(service.snapshot)

    @app.get("/", include_in_schema=False)
    async def index():
        # Request for the home page → the application HTML file.
        # Example: GET / → HTTP 200 with the contents of frontend/index.html.
        return FileResponse(FRONTEND / "index.html")

    app.mount("/static", StaticFiles(directory=FRONTEND), name="static")
    return app


app = create_app()
