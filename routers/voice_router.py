"""Voice input for the report chat: audio in, text out.

The chat's mic button used to rely only on the browser's own speech recognition. That
engine makes the user pick ONE language (English or Hindi), so the Hinglish people actually
speak ("mera turnover 50 lakh hai, term loan chahiye") came out garbled, and it has no way
to be told the finance words it keeps mishearing (CMA, DSCR, MSME, PMEGP...).

This endpoint takes the recorded clip and runs it through OpenAI's transcription model with
a vocabulary prompt. The browser engine stays as the fallback (VoiceInputButton.jsx): it is
used when this is switched off, when no OpenAI key is set, or when a call here fails.

Nothing is stored: the clip is read into memory, sent once, and dropped.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from config import settings
from dependencies import get_current_user
from models.user_model import User
from services import signup_guard as guard

logger = logging.getLogger("voice")

router = APIRouter(prefix="/voice", tags=["Voice"])

# The frontend stops recording at 2 minutes; Opus at that length is well under 2 MB.
# The cap is generous for other codecs (Safari's mp4) and still small enough to refuse junk.
MAX_BYTES = 8 * 1024 * 1024
# Per user. A real chat answer is one clip; this leaves room for retries and long sessions.
USER_CLIPS = (40, 3600)
TOO_MANY = "Too many voice messages in a short time. Please wait a few minutes or type your answer."

# Steers the model on script and vocabulary. Written in the register we want back: Roman
# script, Hinglish as spoken, figures as digits with lakh/crore.
VOCAB_PROMPT = (
    "Business owner describing a project for a bank loan / CMA report, speaking Hinglish "
    "or English. Write in Roman script only, never Devanagari. Write amounts as digits: "
    "50 lakh, 2.5 crore, 15%, Rs 10,000. Terms: CMA, DPR, DSCR, MSME, Udyam, PMEGP, Mudra "
    "loan, CGTMSE, term loan, working capital, cash credit, CC limit, OD limit, margin money, "
    "subsidy, collateral, EMI, moratorium, GST, ITR, turnover, net profit, EBITDA, "
    "depreciation, machinery, raw material, debtors, creditors, stock, capacity utilisation. "
    "Example: Mera business manufacturing ka hai, turnover 80 lakh hai aur 25 lakh ka term "
    "loan chahiye machinery ke liye."
)

_EXT = {
    "audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4", "audio/mpeg": "mp3",
    "audio/wav": "wav", "audio/x-wav": "wav", "audio/aac": "m4a", "audio/x-m4a": "m4a",
}


def _enabled() -> bool:
    return settings.VOICE_TRANSCRIBE and bool(settings.OPENAI_API_KEY.strip())


@router.get("/status")
def status(current_user: User = Depends(get_current_user)):
    """Whether the server-side transcription is available, so the button knows which engine
    to use before the user starts speaking."""
    return {"enabled": _enabled()}


@router.post("/transcribe")
def transcribe(audio: UploadFile = File(...),
               current_user: User = Depends(get_current_user)):
    if not _enabled():
        raise HTTPException(status_code=503, detail="Voice transcription is not available.")
    guard.throttle(f"voice:{current_user.id}", *USER_CLIPS, TOO_MANY)

    data = audio.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="Recording is too long. Please keep it under 2 minutes.")
    if len(data) < 1000:          # a click of the button with no speech in it
        return {"text": ""}

    ctype = (audio.content_type or "").split(";")[0].strip().lower()
    ext = _EXT.get(ctype)
    if not ext:
        raise HTTPException(status_code=415, detail="Unsupported audio format.")

    try:
        from openai import OpenAI
        client = OpenAI(api_key=settings.OPENAI_API_KEY.strip(), timeout=60, max_retries=1)
        resp = client.audio.transcriptions.create(
            model=settings.OPENAI_TRANSCRIBE_MODEL.strip() or "gpt-4o-transcribe",
            file=(f"clip.{ext}", data, ctype),
            prompt=VOCAB_PROMPT,
            response_format="text",
        )
    except Exception as exc:
        logger.warning("voice: transcription failed (%s)", str(exc)[:200])
        # 409, not 5xx: the frontend falls back to the browser engine on any failure, and a
        # 5xx can be swapped for a generic proxy error page.
        raise HTTPException(status_code=409, detail="Could not transcribe the recording.")

    text = resp if isinstance(resp, str) else getattr(resp, "text", "") or ""
    return {"text": text.strip()}
