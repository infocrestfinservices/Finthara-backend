import logging
import secrets

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from config import settings
from database import Base, engine, ensure_columns, ensure_nullable, ensure_index  # Auto-table creation import

from routers.industry_router import router as industry_router
from routers.country_router import router as country_router
from routers.purpose_router import router as purpose_router
from routers.ai_router import router as ai_router
from routers.voice_router import router as voice_router
from routers.project_router import router as project_router
from routers.analysis_router import router as analysis_router
from routers.auth_router import router as auth_router
from routers.generation_router import router as generation_router
from routers.templates_router import router as templates_router
from routers.bank_loan_router import router as bank_loan_router
from routers.payment_router import router as payment_router
from routers.paypal_router import router as paypal_router
from routers.admin_router import router as admin_router
from routers.invoice_router import router as invoice_router
from routers.profile_router import router as profile_router
from routers.team_router import router as team_router
from routers.contact_router import router as contact_router
from routers.feedback_router import router as feedback_router, admin_router as feedback_admin_router
from routers.blog_router import public as blog_router, admin as blog_admin_router, seed_blog_posts
from routers.engine_test_router import router as engine_test_router  # dev only
from routers.real_estate_router import router as real_estate_router  # switch status only

IS_PRODUCTION = settings.ENV.strip().lower() == "production"

# create_all() below only creates a table for a model class that has actually been imported
# somewhere by this point — every OTHER model gets pulled in eagerly by some router's
# top-level `from models.x import Y` (payment_model via payment_router, invoice_model via
# invoice_router, ...), but nothing imports coupon_model that way; every reference to it is a
# lazy, inside-a-function import (admin_router's coupon endpoints, services/coupons.py). On an
# already-provisioned database this is invisible — the table already exists — which is exactly
# what let it go unnoticed; a genuinely FRESH database would create every table except this
# one, and the first coupon ever applied would fail with "no such table: coupons".
from models.coupon_model import Coupon, CouponRedemption  # noqa: F401
# Team seats: same reasoning — every reference to these is inside a function/router body,
# so create_all() only learns about the tables if they are imported here too. team_router
# does import them eagerly, but keep it explicit and independent of router wiring.
from models.company_model import CompanyUser, CompanyInvitation  # noqa: F401
from models.audit_log_model import AuditLog  # noqa: F401
from models.extra_seat_model import ExtraSeat  # noqa: F401  (paid team seats)
# Background report-generation jobs — same reason (only referenced inside function bodies).
from models.generation_job_model import GenerationJob  # noqa: F401
# Every version of a report (v1, v2 ...) kept for download and audit after a regeneration.
from models.report_version_model import ReportVersion  # noqa: F401

# Blog posts and images (blog_router imports these too; listed here for the same reason).
from models.blog_model import BlogPost, BlogImage  # noqa: F401
# Feedback form responses (super admin → Feedback tab).
from models.feedback_model import Feedback  # noqa: F401

# Create all database tables on startup (Neon / Supabase Fix)
Base.metadata.create_all(bind=engine)
# The launch blog posts, written once into an empty blog table.
seed_blog_posts()

# Columns added to models after their table already existed — create_all above never alters
# an existing table, so these need an explicit ALTER TABLE. See database.ensure_columns.
ensure_columns("users", {
    "billing_state": "VARCHAR",
    "billing_gstin": "VARCHAR",
    "billing_company": "VARCHAR",
    "phone": "VARCHAR",
    "avatar_url": "VARCHAR",
    "theme_preference": "VARCHAR NOT NULL DEFAULT 'system'",
    "notify_email": "BOOLEAN NOT NULL DEFAULT true",
    "pending_email": "VARCHAR",
    "pending_email_otp": "VARCHAR",
    "pending_email_otp_expires_at": "TIMESTAMP",
    "totp_secret": "VARCHAR",
    "totp_enabled": "BOOLEAN NOT NULL DEFAULT false",
    "totp_backup_codes": "VARCHAR",
    "is_deleted": "BOOLEAN NOT NULL DEFAULT false",
    "deleted_at": "TIMESTAMP",
    "report_credits": "INTEGER NOT NULL DEFAULT 0",
    "is_super_admin": "BOOLEAN NOT NULL DEFAULT false",
})
ensure_columns("projects", {
    "paid_with_credit": "BOOLEAN NOT NULL DEFAULT false",
    "regenerations_used": "INTEGER NOT NULL DEFAULT 0",
    "regeneration_credits": "INTEGER NOT NULL DEFAULT 0",
})
ensure_columns("payments", {
    "gateway": "VARCHAR NOT NULL DEFAULT 'razorpay'",
    "paypal_order_id": "VARCHAR",
    "paypal_capture_id": "VARCHAR",
    "cashfree_order_id": "VARCHAR",
    "cashfree_payment_id": "VARCHAR",
    "taxable_amount": "DOUBLE PRECISION",
    "tax_rate": "DOUBLE PRECISION",
    "cgst": "DOUBLE PRECISION",
    "sgst": "DOUBLE PRECISION",
    "igst": "DOUBLE PRECISION",
    "customer_state": "VARCHAR",
    "customer_gstin": "VARCHAR",
    "customer_company": "VARCHAR",
    "project_id": "INTEGER",
    "extra_seat_id": "INTEGER",
})
ensure_index("ix_payments_cashfree_order_id", "payments", "cashfree_order_id", unique=True)
ensure_index("ix_payments_cashfree_payment_id", "payments", "cashfree_payment_id")
# razorpay_order_id was NOT NULL when every payment was a Razorpay payment; a PayPal row has
# no Razorpay order at all. See models/payment_model.py.
ensure_nullable("payments", "razorpay_order_id")
ensure_index("ix_payments_paypal_order_id", "payments", "paypal_order_id", unique=True)
ensure_columns("invoices", {
    "customer_gstin": "VARCHAR",
    "customer_company": "VARCHAR",
    "tax_note": "VARCHAR",
})
ensure_columns("webhook_events", {
    "gateway": "VARCHAR NOT NULL DEFAULT 'razorpay'",
})
ensure_index("ix_webhook_events_gateway", "webhook_events", "gateway")

app = FastAPI(
    title="AI Feasibility Study & Project Report Generator",
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# Parse CORS origins safely
if isinstance(settings.cors_origins, str):
    cors_origins_list = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
else:
    cors_origins_list = list(settings.cors_origins)

# Fallback so server never crashes on CORS mismatch
if not cors_origins_list:
    cors_origins_list = ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if not IS_PRODUCTION else cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

app.include_router(industry_router)
app.include_router(country_router)
app.include_router(purpose_router)
app.include_router(ai_router)
app.include_router(voice_router)
app.include_router(project_router)
app.include_router(analysis_router)
app.include_router(auth_router)
app.include_router(generation_router)
app.include_router(templates_router)
app.include_router(bank_loan_router)
app.include_router(payment_router)
app.include_router(paypal_router)
app.include_router(admin_router)
app.include_router(invoice_router)
app.include_router(profile_router)
app.include_router(team_router)
app.include_router(contact_router)
app.include_router(feedback_router)
app.include_router(feedback_admin_router)
app.include_router(blog_router)
app.include_router(blog_admin_router)
# Real Estate switch status (GET /real-estate/status -> {"enabled": false} unless the
# backend's REAL_ESTATE_ENABLED is on). Read-only; changes nothing else.
app.include_router(real_estate_router)

if not IS_PRODUCTION:
    app.include_router(engine_test_router)


# Safety net for a bug nobody has written a specific except-clause for yet. Starlette's own
# default for an unhandled exception is a bare 500, and on this host that is indistinguishable
# from a dead server: App Platform's edge substitutes its own generic "Error code: 502" page
# for any 5xx the app returns instead of forwarding the body (confirmed from Runtime Logs —
# see the individual routers, which were all switched from 502/503/500 to 409 one exception at
# a time before this existed). This is the catch-all so the NEXT uncaught crash — wherever it
# turns out to be — reaches the browser as a real, readable error instead of a blank platform
# page, without having to find it by hand first. It only fires for exceptions nothing more
# specific has already turned into an HTTPException, so every deliberate status code in the
# routers above is unaffected.
logger = logging.getLogger("unhandled")


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=409, content={"detail": "Something went wrong. Please try again."})


@app.on_event("startup")
def _register_folder_templates():
    import logging
    try:
        from services.template_upload_service import scan_templates_dir
        added = scan_templates_dir()
        ok = [a for a in added if a.get("template_id")]
        if added:
            logging.getLogger("templates").info(
                "startup: registered %d folder template(s); %d skipped/errored",
                len(ok), len(added) - len(ok))
    except Exception:
        logging.getLogger("templates").warning("startup template scan failed", exc_info=True)


@app.on_event("startup")
def _fail_orphaned_generation_jobs():
    """A deploy or a restart leaves any in-flight generation job stuck at 'running' with
    nothing working it. Fail those so a browser polling one gets a clear answer."""
    import logging
    try:
        from services.generation_jobs import sweep_stale
        n = sweep_stale()
        if n:
            logging.getLogger("gen_jobs").info("startup: failed %d orphaned generation job(s)", n)
    except Exception:
        logging.getLogger("gen_jobs").warning("startup job sweep failed", exc_info=True)


@app.on_event("startup")
async def _purge_unverified_accounts():
    """Bot sign-ups never verify. Clear unverified accounts older than three days on start,
    then every six hours (services/signup_guard.py)."""
    import asyncio
    import logging
    log = logging.getLogger("signup_guard")

    def run_once():
        from database import SessionLocal
        from services.signup_guard import purge_unverified
        db = SessionLocal()
        try:
            return purge_unverified(db)
        finally:
            db.close()

    async def loop():
        while True:
            try:
                await asyncio.to_thread(run_once)
            except Exception:
                log.warning("unverified-account purge failed", exc_info=True)
            await asyncio.sleep(6 * 3600)

    asyncio.get_event_loop().create_task(loop())


@app.get("/")
def home():
    return {"message": "Backend is working"}

@app.get("/health")
def health():
    return {"status": "healthy"}


_basic = HTTPBasic(auto_error=False)


def _docs_guard(credentials: HTTPBasicCredentials = Depends(_basic)):
    if not IS_PRODUCTION:
        return True
    if not settings.DOCS_PASSWORD:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    
    ok_user = secrets.compare_digest((credentials.username if credentials else ""),
                                     settings.DOCS_USER)
    ok_pass = secrets.compare_digest((credentials.password if credentials else ""),
                                     settings.DOCS_PASSWORD)
    if not (ok_user and ok_pass):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authorised",
            headers={"WWW-Authenticate": "Basic"},
        )
    return True


@app.get("/openapi.json", include_in_schema=False)
def openapi_schema(_=Depends(_docs_guard)):
    return app.openapi()


@app.get("/docs", include_in_schema=False)
def swagger_ui(_=Depends(_docs_guard)):
    return get_swagger_ui_html(openapi_url="/openapi.json", title="API docs")