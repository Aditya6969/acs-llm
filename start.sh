#!/bin/sh
set -e

alembic upgrade head
python -m pipeline.cli embed
exec uvicorn api.main:app --host 0.0.0.0 --port "${PORT:-8000}"
