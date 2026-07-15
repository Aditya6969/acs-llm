"""Voice endpoints: speech-to-text for student answers and text-to-speech for
examiner replies. Both use the OpenAI API (same key as embeddings).

TTS output is cached on disk keyed by message id -- an assistant message's text
never changes after creation, so replays are free.
"""
from __future__ import annotations

import functools
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import Response
from openai import OpenAI
from sqlalchemy.orm import Session

from api.auth import get_current_user
from api.db import get_db
from api.models import ChatMessage, ChatSession, MessageRole, User
from pipeline.sources import DATA_DIR

router = APIRouter(prefix="/voice", tags=["voice"])

STT_MODEL = "whisper-1"
TTS_MODEL = "tts-1"
TTS_VOICE = "alloy"
MAX_AUDIO_BYTES = 25 * 1024 * 1024  # whisper's upload cap

# Vocabulary hint: aviation terms the transcriber would otherwise mangle.
STT_PROMPT = (
    "FAA instrument rating checkride oral exam. Terms: VOR, ILS, RNAV, GPS, LPV, LNAV, VNAV, "
    "METAR, TAF, NOTAM, IFR, VFR, PIC, ATC, DME, ADF, HSI, MEL, TOMATO FLAMES, 91.205, 61.57, "
    "IPC, instrument proficiency check, holding pattern, glidepath, decision altitude, MDA, DA, "
    "minimums, alternate, icing, pitot-static, transponder, altimeter, approach plate."
)

TTS_CACHE_DIR = DATA_DIR / "tts_cache"


@functools.lru_cache(maxsize=1)
def _get_openai() -> OpenAI:
    return OpenAI()


@router.post("/sessions/{session_id}/transcribe")
async def transcribe(
    session_id: uuid.UUID,
    audio: UploadFile,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    session = (
        db.query(ChatSession)
        .filter(ChatSession.id == session_id, ChatSession.user_id == user.id)
        .first()
    )
    if session is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    data = await audio.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio upload")
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio too large")

    filename = audio.filename or "answer.webm"
    result = _get_openai().audio.transcriptions.create(
        model=STT_MODEL,
        file=(filename, data, audio.content_type or "audio/webm"),
        prompt=STT_PROMPT,
    )
    return {"text": result.text}


@router.get("/messages/{message_id}/audio")
def message_audio(
    message_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    message = (
        db.query(ChatMessage)
        .join(ChatSession, ChatMessage.session_id == ChatSession.id)
        .filter(ChatMessage.id == message_id, ChatSession.user_id == user.id)
        .first()
    )
    if message is None:
        raise HTTPException(status_code=404, detail="Message not found")
    if message.role != MessageRole.ASSISTANT or not message.content.strip():
        raise HTTPException(status_code=400, detail="No speakable content on this message")

    TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = TTS_CACHE_DIR / f"{message_id}.mp3"
    if not cache_path.exists():
        speech = _get_openai().audio.speech.create(
            model=TTS_MODEL,
            voice=TTS_VOICE,
            input=_speakable(message.content),
        )
        cache_path.write_bytes(speech.content)

    return Response(content=cache_path.read_bytes(), media_type="audio/mpeg")


def _speakable(text: str) -> str:
    """Strip formatting the TTS voice would otherwise read out loud."""
    text = re.sub(r"[*_`#>]", "", text)
    text = text.replace("--", ", ")
    text = re.sub(r"\[S\d+\]", "", text)  # citation tags
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()[:4000]  # tts input cap
