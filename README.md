# ACS Readiness LLM

Building toward the product described in `product.md`: a working self-study app for
checkride prep across three tracks -- Private Pilot (FAA-S-ACS-6C), Instrument
Rating (FAA-S-ACS-8C), and Commercial Pilot (FAA-S-ACS-7B), all Airplane. A Python
pipeline pulls the approved FAA source documents, parses each ACS into its Area of
Operation -> Task -> Element structure, chunks the supporting handbooks/regulations
into citable text, and embeds all of it into a local vector store.

The examiner is deliberately **not** an improvising LLM. An offline generation stage
(`pipeline/generate_questions.py`, Claude Opus) builds a **question bank**: 2-3
DPE-style oral questions per ACS element, each with an explicit grading rubric of
key points tied to real source chunks (citations are validated -- a key point citing
a chunk that wasn't retrieved is rejected at generation time, as is a question that
leaks its own answer). At session time the backend builds a **plan of action** (the
element order and assigned questions, weighted toward the student's weak/stale
areas) and the LLM's job narrows to: present the assigned question naturally, grade
the answer against the stored key-point checklist, probe misses with the stored
follow-ups. Grading quality is regression-tested by a golden-answer eval harness
(`pytest -m eval`).

A FastAPI backend serves the corpus, handles Clerk-authenticated accounts and
Postgres-backed sessions, streams Claude Sonnet 5 replies over SSE with real FAA
source citations, and tracks readiness per element: key-points-hit ratios with
recency decay, a review queue of missed concepts, and a recommended next task.
Voice is built in -- push-to-talk transcription (Whisper) for answers, spoken
examiner replies (TTS, disk-cached). Three session modes: **tutor** (teaches, never
fails anyone), **checkride** (strict single-task simulated oral -- retry limits, no
teaching, pass/fail per element, debrief), and **full mock oral** (the flagship: a
scenario-framed plan of action spanning every Area of Operation of the rating, like
the real thing). A Next.js frontend ties it together: pick a rating tab, a task and
a mode -- or the review queue's suggestion -- and talk to the examiner.

See `C:\Users\Adi\.claude\plans\glimmering-popping-cook.md` for the full design.

## Setup

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env   # then fill in OPENAI_API_KEY, ANTHROPIC_API_KEY, POSTGRES_*, CLERK_ISSUER

docker compose up -d              # starts Postgres (requires Docker Desktop running)
alembic upgrade head              # creates users / chat_sessions / chat_messages tables
```

Frontend (`frontend/`, Next.js + Clerk):

```
cd frontend
npm install
npm run dev
```

`frontend/.env.local` needs `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY`
(from your Clerk app -- `clerk env pull` fetches these automatically once the
project is linked with `clerk init`), and `NEXT_PUBLIC_API_URL` (defaults to
`http://localhost:8000`).

## Usage

```
python -m pipeline.cli fetch          # download all approved sources to data/raw/
python -m pipeline.cli parse          # parse ACS + chunk handbooks/regs to data/processed/
python -m pipeline.cli verify         # check for FAA source drift + structural validity
python -m pipeline.cli all            # fetch + parse + verify

python -m pipeline.cli embed          # embed the corpus into the local Chroma vector store
python -m pipeline.cli embed --force  # re-embed everything, ignoring the content-hash cache
python -m pipeline.cli query "holding pattern entry procedures"
python -m pipeline.cli query "cross country fuel reserves" --source-id acs-8c -k 3
```

`embed`/`query` require `OPENAI_API_KEY` (uses `text-embedding-3-small`; embedding the
whole corpus costs about $0.06). Re-running `embed` only pays for items whose text
changed since the last run (content-hash cache at `data/vectorstore/embed_manifest.json`).

```
python -m pipeline.cli questions --rating acs-8c   # generate the question bank + rubrics
```

`questions` requires `ANTHROPIC_API_KEY` (one Claude Opus call per element; a full
rating is ~$20-35 one-time). Output goes to `data/processed/questions/{rating}.json`
(committed, hand-editable). A content-hash manifest makes re-runs incremental, every
element must pass citation/answer-leak/shape validation, and the command exits
nonzero if any element ends up without coverage. `verify` also validates bank
structure and coverage.

### API server

```
uvicorn api.main:app --reload
```

- `GET  /health`
- `GET  /acs/areas` -- full Area -> Task -> Element tree
- `GET  /acs/tasks/{task_code}` -- e.g. `/acs/tasks/IR.III.B`
- `GET  /acs/elements/{element_code}` -- e.g. `/acs/elements/IR.I.A.K1`
- `POST /search` -- body `{"query": "...", "k": 5, "source_id": null}`, semantic search
  over the embedded corpus (requires `OPENAI_API_KEY`, same as `pipeline.cli query`)

All `/chat/*` routes require `Authorization: Bearer <Clerk session token>`:

- `POST /chat/sessions` -- body `{"task_code": "IR.III.B", "mode": "tutor" | "checkride"}`
  (`mode` defaults to `"tutor"`), 404 if the task code doesn't exist in the ACS corpus.
- `GET  /chat/sessions` -- the current user's sessions.
- `GET  /chat/sessions/{id}` -- session + its messages; 404 if missing or owned by
  someone else.
- `POST /chat/sessions/{id}/messages` -- body `{"content": "..."}`, stores a
  `role="user"` message without triggering the AI (used by tests; the real chat
  flow below is what the frontend uses).
- `GET  /chat/sessions/{id}/messages`
- `POST /chat/sessions/{id}/respond` -- **SSE**. Body `{"content": "..."}` (omit/empty
  for the session's opening question). 409 if the session has already ended. Claude
  Sonnet 5 streams its reply (question or feedback) as
  `data: {"type": "delta", "text": "..."}` events, then a final
  `data: {"type": "done", "message_id": ..., "evaluation": ..., "checkride_result":
  "pass" | "fail" | null, "sources": [...], "task_progress": {progress_pct,
  elements_touched, elements_total} | null, "session_complete": bool}` once the turn
  is persisted -- `task_progress` lets the frontend update its bar live without a
  follow-up fetch, `sources` is the resolved reference material this reply actually
  cited (see below), and `session_complete` is true if this turn just auto-ended the
  session (see below). Requires `ANTHROPIC_API_KEY`. See `api/chat_llm.py` for the
  prompt/tool design (streamed text for the chat UI + `record_progress` for
  structured grading + `cite_sources` for source attribution, all in the same turn)
  and its two system prompts (tutor vs. checkride).
- `POST /chat/sessions/{id}/end` -- explicitly ends a session (idempotent).
  Sessions also auto-end: **tutor** mode at 100% task progress (every element
  best-quality strong/adequate); **checkride** mode once every element has been
  *addressed* at all, pass or fail -- a session with failures still ends and shows
  its debrief instead of hanging open forever.
- `GET  /progress/tasks` -- `[{task_code, task_title, progress_pct, elements_touched,
  elements_total}]` for every ACS task, derived from `ElementProgress` rows.
- `GET  /progress/tasks/{task_code}` -- same, plus a per-element breakdown
  (`best_quality`, `last_quality`, `times_addressed`).

The first request from a given Clerk user lazily creates their local `User` row
(`api/auth.py`) -- no webhook needed for MVP.

Run `pytest` to check the ACS parser against the real downloaded PDF (skips if not
fetched), the read-only API endpoints, the chat endpoints, the LLM turn logic
(`api/chat_llm.py`, fully mocked -- no live API calls), and the progress rollup math
-- all against an in-memory SQLite DB + a mocked auth user, so no live Postgres/
Clerk/Anthropic needed for tests. The `/search` test skips if `OPENAI_API_KEY`
isn't set.

## Approved sources

The full allow-list lives in `pipeline/sources.py`. Nothing is ever fetched unless
it's listed there. Every fetch is recorded in `data/sources/manifest.yaml` with its
URL, retrieval timestamp, and sha256, so provenance is auditable.

## Layout

```
pipeline/
  sources.py        allow-list of approved FAA / eCFR sources
  schema.py          Pydantic models: AcsDocument (Area/Task/Element), ChunkedDocument
  download.py         fetches sources, updates manifest.yaml
  parse_acs.py         parses FAA-S-ACS-8C into the Area/Task/Element tree
  parse_handbook.py    chunks handbooks (PDF) and eCFR parts (XML)
  tag_acs_links.py     rule-based linking of chunks to ACS Task codes
  embed.py              embeds ACS elements + chunks into Chroma, exposes query()
  verify.py            structural + freshness checks
  cli.py                orchestrates all of the above

data/
  raw/               downloaded source files
  processed/         structured JSON output (the schema.py contract)
  sources/manifest.yaml
  vectorstore/
    chroma/          persisted Chroma collection (acs_instrument_rating)
    embed_manifest.json   content-hash cache, mirrors sources/manifest.yaml

api/
  main.py            FastAPI app, CORS, health check, includes routers
  acs_store.py        in-memory index over the parsed ACS tree
  schemas.py           SearchRequest/SearchHit/SearchResponse
  db.py                 SQLAlchemy engine/session, get_db() dependency
  models.py              User / ChatSession (incl. mode, ended_at) / ChatMessage
                         (incl. sources) / ElementProgress (last_quality +
                         best_quality) ORM models
  auth.py                 Clerk JWT verification -> get_current_user() dependency
  chat_schemas.py           chat request/response Pydantic models
  chat_llm.py                Claude Sonnet 5 turn logic: context building (tags
                              retrieved chunks [S1], [S2]... for citation), tutor
                              vs. checkride system prompts, record_progress +
                              cite_sources tools, _attempt_context() (backend-
                              computed retry counts), _source_url() (resolves a
                              source_id to a real, page-anchored FAA/eCFR link via
                              data/sources/manifest.yaml), stream_turn()
  progress_service.py          turns record_progress payloads into ElementProgress
                                rows; derives the MVP task-progress percentage
  progress_schemas.py            progress response Pydantic models
  routers/
    acs.py             GET /acs/areas, /acs/tasks/{code}, /acs/elements/{code}
    search.py           POST /search (wraps pipeline.embed.query)
    chat.py               /chat/sessions, .../messages, .../respond (SSE), .../end
    progress.py            GET /progress/tasks, /progress/tasks/{code}

alembic/             DB migrations (targets api.models.Base.metadata)
docker-compose.yml   local Postgres

frontend/            Next.js (App Router) + Clerk
  proxy.ts             Clerk middleware; "/" and /sign-in|/sign-up are public,
                        everything else (incl. /dashboard, /chat) requires auth
  app/dashboard/       ACS area/task picker with per-task progress bars
                        (TaskPicker.tsx) + separate Tutor/Checkride start buttons
                        + a "resume session" list
  app/chat/[sessionId]/  the real chat UI: loads history, auto-fetches the
                          opening question, streams AI replies via SSE, shows
                          quality + pass/fail tags on graded messages, a
                          "Sources (N)" toggle under any reply that cited
                          reference material (doc title, page/section, a search
                          hint, and a link to the real source), a live
                          task-progress bar, a mode badge, Leave (back to
                          dashboard, session stays open) and End session
                          buttons, a completion banner, and (checkride mode) a
                          debrief panel listing pass/fail per element addressed
  app/progress/ProgressDetail.tsx  shared modal (used by both the dashboard and
                                    the chat header): click a progress bar to see
                                    every element's best/last quality + attempt count
```

## Known limitations (by design, for this pass)

- Chunk-to-ACS-task linking (`tag_acs_links.py`) is keyword overlap, not embeddings.
  It's a coarse first pass; a natural upgrade now that embeddings exist is to link
  chunks to ACS elements by vector similarity instead.
- `parse_handbook.py`'s chapter detection only recognizes bare "Chapter N" headings.
  The AIM doesn't use that heading style, so its chunks fall back to a generic
  "Front Matter" section label -- still fully valid/searchable by page number, just
  without a nice chapter title.
- References to aircraft-specific POH/AFM, individual ACs, and Chart Supplements
  aren't linkable since those aren't part of the ingested corpus.
- `embed.py` never deletes stale vector-store entries if a source's chunk ids change
  shape (e.g. re-chunking with a different chunk size). Not an issue yet since chunk
  ids are stable, but worth a `--reset` option before that changes.
- `api/auth.py` reads the `email` claim off the Clerk session token if present, but
  Clerk's default session token doesn't include it unless you add a custom JWT
  template -- so `users.email` is empty for now. Not load-bearing yet (everything
  keys off `clerk_user_id`), but worth fixing before email-based features exist.
- **Progress formula is an explicit MVP choice, not the final one.** product.md
  flags the real formula as an open decision ("may eventually include performance
  quality, recency, repeated success, difficulty, and coverage"). The current
  formula (`api/progress_service.py`) is coverage-weighted-by-*best-ever*-quality:
  `# elements whose best-ever grade is strong/adequate / total elements in the task`.
  `ElementProgress` tracks both `best_quality` (drives the percentage, never
  regresses) and `last_quality` (surfaced in the UI for "what did they just do").
  No recency decay, no difficulty weighting yet.
- `record_progress` grades the whole answer with one `overall_quality`, applied to
  every element it lists as addressed (downgraded to "weak" for elements listed as
  not-demonstrated). It doesn't grade each element independently within one answer.
- A session that hits 100% auto-ends -- there's no way to reopen it and keep
  practicing the same task in the same session; starting a new session for that
  task begins a fresh chat history but progress carries over (it's per-user-per-
  element, not per-session).
- No session-level or cross-area "readiness profile" rollup yet -- only per-task
  progress.
- **Checkride mode's retry/fail policy is prompt-driven, not code-enforced.** The
  mechanics that matter for data integrity (retry counting via `_attempt_context()`,
  `checkride_result` logging, mode-aware auto-termination) are deterministic and
  tested. But getting Claude to *always* attach a new, genuinely-different question
  to the same message as a pass/fail verdict is a prompting problem, not fully solved
  yet -- live testing showed it sometimes needs a follow-up turn to actually move on.
  Real conversational answers (vs. deliberately terse test inputs) seem to fare
  better; worth another pass if this shows up often in practice.
- **Two tool calls are now mandatory every turn** (`record_progress` when evaluating,
  `cite_sources` always) -- this caused a real regression during Step 8 where the
  model sometimes returned *only* tool calls and no visible text on the opening
  question. Fixed by adding an explicit "always include visible text" rule shared by
  both system prompts, verified live across several tasks -- but it's a prompt
  instruction, not a hard guarantee, so watch for empty-looking messages if more
  tools get added later.
- Source citation only covers the retrieved handbook/reg chunks (IFH, IPH, AIM, 14
  CFR 61/91) -- the ACS element text itself is never cited as a "source" since it's
  already fully visible elsewhere in the app. `#page=N` PDF anchors work in Chrome/
  Firefox/Edge's built-in viewer but aren't a universal PDF standard; the eCFR link
  is a best-effort regex parse of the section number out of the chunk's heading and
  falls back to the raw (less friendly) manifest URL if that parse fails.
