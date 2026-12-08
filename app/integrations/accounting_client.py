"""Client for the supplied mock Accounting API.
The API is the source of truth; this client never invents success.

This is the concrete AccountingGateway adapter (app.core.interfaces);
business logic depends on the protocol, never on this class.
"""
import httpx

from app.config import settings
from app.core.exceptions import AccountingError
from app.core.interfaces import AccountingGateway


class AccountingClient(AccountingGateway):
    def __init__(self, base_url: str | None = None, api_key: str | None = None, timeout: float = 15.0):
        self.base_url = (base_url or settings.accounting_api_url).rstrip("/")
        self.api_key = api_key or settings.accounting_api_key
        self.timeout = timeout

    def _headers(self):
        return {"X-API-Key": self.api_key}

    def _request(self, method: str, path: str, **kw) -> dict:
        try:
            with httpx.Client(timeout=self.timeout, trust_env=False) as c:
                resp = c.request(method, f"{self.base_url}{path}", headers=self._headers(), **kw)
        except httpx.TimeoutException as e:
            raise AccountingError(f"Accounting API timeout: {e}", "TIMEOUT") from e
        except httpx.HTTPError as e:
            raise AccountingError(f"Accounting API unreachable: {e}", "UNAVAILABLE") from e
        try:
            body = resp.json()
        except ValueError:
            raise AccountingError(f"Accounting API returned non-JSON (HTTP {resp.status_code})",
                                  "BAD_RESPONSE")
        if not body.get("success"):
            err = body.get("error") or {}
            raise AccountingError(err.get("message", "Accounting API error"),
                                  err.get("code", "ACCOUNTING_ERROR"), err.get("details"))
        data = body.get("data")
        if not isinstance(data, dict):
            # A success envelope without a data object is a malformed
            # response, not a KeyError for callers to trip over.
            raise AccountingError("Accounting API response is missing its "
                                  "'data' object", "BAD_RESPONSE")
        return data

    def health(self) -> dict:
        try:
            with httpx.Client(timeout=5.0, trust_env=False) as c:
                resp = c.get(f"{self.base_url}/health")
            body = resp.json()
            return body.get("data", {}) if body.get("success") else {}
        except Exception:
            return {}

    def get_partners(self) -> list[dict]:
        return self._request("GET", "/partners")["partners"]

    def get_tax_codes(self) -> list[dict]:
        return self._request("GET", "/tax-codes")["tax_codes"]

    def list_invoices(self) -> list[dict]:
        return self._request("GET", "/invoices")["invoices"]

    def find_registration(self, partner_code: str, invoice_number: str) -> dict | None:
        """Used before any re-registration after an uncertain timeout:
        check whether the API already holds this invoice."""
        for rec in self.list_invoices():
            if rec["partner_code"] == partner_code and rec["invoice_number"] == invoice_number:
                return rec
        return None

    def register_invoice(self, payload: dict) -> dict:
        return self._request("POST", "/invoices", json=payload)

    def clear_all(self) -> dict:
        return self._request("DELETE", "/invoices")
