"""FastAPI app exposing the ACS tree and semantic search over the FAA corpus.

Run with: uvicorn api.main:app --reload
"""
from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routers import acs, aircraft, chat, progress, search, voice

app = FastAPI(title="ACS Readiness API", version="0.1.0")

# Comma-separated list, e.g. "http://localhost:3000,https://my-app.vercel.app"
_origins = os.environ.get("FRONTEND_ORIGINS", "http://localhost:3000")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(acs.router)
app.include_router(aircraft.router)
app.include_router(search.router)
app.include_router(chat.router)
app.include_router(progress.router)
app.include_router(voice.router)


@app.get("/health")
def health():
    return {"status": "ok"}
