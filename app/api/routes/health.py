"""Health route: app liveness plus Accounting API reachability."""
from fastapi import APIRouter, Depends

from app.api.deps import get_accounting_gateway
from app.core.interfaces import AccountingGateway

router = APIRouter(tags=["health"])


@router.get("/api/health")
def health(gateway: AccountingGateway = Depends(get_accounting_gateway)):
    accounting = gateway.health()
    return {"app": "ok", "accounting_api": accounting or "unreachable",
            "accounting_api_ok": bool(accounting)}
