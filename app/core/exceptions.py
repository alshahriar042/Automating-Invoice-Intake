class AppError(Exception):
    def __init__(self, message: str, code: str = "APP_ERROR"):
        super().__init__(message)
        self.message, self.code = message, code


class ExtractionError(AppError):
    def __init__(self, message: str):
        super().__init__(message, "EXTRACTION_FAILED")


class AccountingError(AppError):
    def __init__(self, message: str, code: str = "ACCOUNTING_ERROR", details=None):
        super().__init__(message, code)
        self.details = details or {}
