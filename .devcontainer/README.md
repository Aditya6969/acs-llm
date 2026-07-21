# Using this Codespace

First boot runs automatically (`pip install`, `npm install`, and copies `.env` /
`frontend/.env.local` from their `.example` templates). You still need to fill in real
values -- edit the two files directly in this Codespace (never commit them):

- **`.env`** -- `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `POSTGRES_PASSWORD`, `CLERK_ISSUER`
- **`frontend/.env.local`** -- `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY`

Then, in the integrated terminal:

```bash
docker compose up -d              # starts Postgres
alembic upgrade head              # creates/updates tables
python -m uvicorn api.main:app --reload --host 0.0.0.0   # backend on :8000
```

In a second terminal:

```bash
cd frontend && npm run dev -- --hostname 0.0.0.0   # frontend on :3000
```

Codespaces auto-forwards ports 8000/3000/5432 -- a "Ports" toast/tab shows the public
URLs. Set port 3000 to **Public** visibility if you want to open it straight from
Safari without a GitHub-auth redirect getting in the way.

Free tier: 120 core-hours/month; a 2-core Codespace uses that at 60 hours of *wall
time*, and auto-sleeps after 30 min idle (doesn't count against the quota while
asleep). Stop it manually when done for the day to be safe:

```bash
gh codespace stop
```
