FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY api/ api/
COPY pipeline/ pipeline/
COPY alembic/ alembic/
COPY alembic.ini .
COPY data/processed/ data/processed/
COPY data/sources/ data/sources/

# data/vectorstore/ is intentionally not copied in -- it's rebuilt from
# data/processed/ at container start (see start.sh) so the Chroma index is
# regenerated deterministically from source instead of shipping a stale binary
# blob in the image. A Railway volume mounted at /app/data/vectorstore makes
# that a no-op after the first boot (embed() skips unchanged items).
COPY start.sh .
RUN chmod +x start.sh

ENV PORT=8000
EXPOSE 8000

CMD ["./start.sh"]
