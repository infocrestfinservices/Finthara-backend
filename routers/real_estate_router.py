"""Real Estate switch status for the frontend. REAL ESTATE ONLY.

The frontend shows the Real Estate card in Bank Loan only when this says enabled, so the
backend switch (REAL_ESTATE_ENABLED, default OFF) is the single source of truth -- there is
no separate frontend build flag that could disagree with it."""

from fastapi import APIRouter

from services import real_estate_bank_loan as rebl

router = APIRouter(prefix="/real-estate", tags=["Real Estate"])


@router.get("/status")
def real_estate_status():
    return {"enabled": rebl.enabled()}
