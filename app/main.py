"""FastAPI application assembly: routers, static files, HTML pages.

Page handlers only fetch (via InvoiceRepository / the AccountingGateway
dependency) and render; presentation shaping lives in
app.services.invoice_presenter, business logic in the services.
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api.deps import get_accounting_gateway, get_invoice_repository
from app.api.routes import accounting, dashboard, health, invoices
from app.config import settings
from app.core.interfaces import AccountingGateway
from app.core.logging import get_logger
from app.db import SessionLocal, init_db
from app.repositories.invoice_repository import InvoiceRepository
from app.services import (accounting_panel_service, invoice_presenter,
                        invoice_service, queue_service)

logger = get_logger(__name__)

BASE = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        reset = invoice_service.recover_stale_registrations(db)
        if reset:
            logger.warning("Reset %d stale REGISTERING invoice(s) at startup", reset)
    finally:
        db.close()
    queue_service.start_worker()
    yield


app = FastAPI(title="Invoice Intake Automation", lifespan=lifespan)
templates = Jinja2Templates(directory=str(BASE / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

app.include_router(health.router)
app.include_router(dashboard.router)
app.include_router(invoices.router)
app.include_router(accounting.router)


@app.get("/accounting", response_class=HTMLResponse)
def accounting_page(request: Request,
                    gateway: AccountingGateway = Depends(get_accounting_gateway)):
    try:
        data = accounting_panel_service.overview(gateway)
    except Exception:
        data = {"api_ok": False, "records": [], "partners": [], "tax_codes": [],
                "totals": {"count": 0, "subtotal": 0, "tax_amount": 0, "total_amount": 0}}
    partner_names = {p["partner_code"]: p["name"] for p in data.get("partners", [])}
    # The template embeds the records/partners JSON via Jinja's `tojson`
    # filter, which HTML-escapes <, > and & — record fields come from
    # untrusted documents, so unescaped dumps here would be stored XSS.
    return templates.TemplateResponse(request, "accounting.html",
                                      {"data": data, "partner_names": partner_names,
                                       "api_url": settings.accounting_api_url})


@app.get("/", response_class=HTMLResponse)
def home(request: Request, repo: InvoiceRepository = Depends(get_invoice_repository)):
    return templates.TemplateResponse(request, "dashboard.html",
                                      {"stats": repo.stats_counts()})


@app.get("/invoices", response_class=HTMLResponse)
def invoice_list_page(request: Request,
                      repo: InvoiceRepository = Depends(get_invoice_repository)):
    items = [invoice_presenter.annotate_failure(inv) for inv in repo.list_all()]
    return templates.TemplateResponse(request, "invoices.html",
                                      {"invoices": items,
                                       "summary": invoice_presenter.list_summary(items)})


@app.get("/invoices/{invoice_id}/review", response_class=HTMLResponse)
def review_page(request: Request, invoice_id: int,
                repo: InvoiceRepository = Depends(get_invoice_repository)):
    inv = repo.get(invoice_id)
    if inv is None:
        # Same guard the API routes have (_get_or_404): without it the
        # template dereferences a None invoice and the page 500s.
        raise HTTPException(404, "Invoice not found")
    return templates.TemplateResponse(request, "invoice_review.html",
                                      {"invoice": inv,
                                       "validation": invoice_presenter.parse_validation(inv),
                                       "is_pdf": invoice_presenter.is_pdf(inv)})
