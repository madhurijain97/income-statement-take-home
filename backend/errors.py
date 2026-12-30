class LedgerError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        # Error code, message and HTTP status → a ledger exception the API can report.
        # Example: LedgerError("SAME_ACCOUNT", "Choose two accounts.") → error with HTTP status 422.
        super().__init__(message)
        self.code = code
        self.status = status
