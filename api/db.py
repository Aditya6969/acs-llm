"""SQLAlchemy engine/session setup for the app's stateful data (users, chat
sessions/messages) -- distinct from the static ACS corpus served out of
data/processed/ via api/acs_store.py, which doesn't need a database."""
from __future__ import annotations

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

load_dotenv()


def normalize_database_url(url: str) -> str:
    """Hosted Postgres addons (Railway, Heroku, etc.) hand back a bare
    postgresql:// URL; SQLAlchemy needs the +psycopg driver scheme."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


DATABASE_URL = normalize_database_url(
    os.environ.get("DATABASE_URL", "postgresql+psycopg://acs_llm:acs_llm@localhost:5432/acs_llm")
)

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
