# Architecture Walkthrough

A component-by-component tour of the system. Read top to bottom once; after that,
each section stands alone as a reference. File paths are relative to the repo root.

---

## 1. The big picture

```mermaid
flowchart LR
    subgraph offline["OFFLINE PIPELINE (your machine, run when sources change)"]
        FAA[FAA PDFs / eCFR XML] --> P[pipeline/: parse + chunk]
        P --> PROC[data/processed/*.json<br/>committed to git]
        PROC --> E[pipeline/embed.py] --> CH[(Chroma vector store<br/>data/vectorstore, gitignored)]
        PROC --> G[pipeline/generate_questions.py<br/>Claude Opus + Haiku judge] --> QB[data/processed/questions/<br/>question bank, committed]
        DOC[FAA doctrine PDFs] --> P
        P --> DPROC[data/processed/doctrine/<br/>excluded from embed] --> DIST[pipeline/distill_doctrine.py] --> EDOC[examiner_doctrine.md<br/>style authority] --> G
    end

    subgraph runtime["RUNTIME"]
        FE[Next.js frontend<br/>Vercel] -->|Clerk JWT| BE[FastAPI backend<br/>Railway]
        BE --> PG[(Postgres<br/>users, sessions, messages, progress)]
        BE --> CH2[(Chroma<br/>rebuilt on boot from data/processed)]
        BE -->|chat turns| CLAUDE[Claude Sonnet 5]
        BE -->|embeddings, STT, TTS| OAI[OpenAI]
    end
```

Two worlds:

- **Offline** (the `pipeline/` package): turns official FAA documents into structured,
  citable, embedded data plus a rubric-graded question bank. Its outputs in
  `data/processed/` are **committed to git** — they ARE the app's knowledge. Run it
  when a source document changes or you add a rating/source.
- **Runtime** (the `api/` package + `frontend/`): serves students. It only *reads*
  `data/processed/`; it never fetches or re-parses FAA content.

The core design principle throughout: **the LLM never decides anything that can be
decided deterministically.** The backend picks the questions, owns the grading
rubric, controls session advancement, validates every id the model reports, and
derives every citation locator from stored text. The LLM's job is conversation and
judgment *within* those rails.

---

## 2. The data pipeline (`pipeline/`)

Run via `python -m pipeline.cli <command>` (see `pipeline/cli.py` for all commands).

### 2.1 Sources — `pipeline/sources.py`

The allow-list. Every document the system may ever ingest is a `Source` entry:
three ACS PDFs (Private `acs-6c`, Instrument `acs-8c`, Commercial `acs-7b`), the
handbooks (IFH, IPH, AFH, PHAK, AIM, ACS Companion, Chart Users' Guide, Aviation
Weather Handbook, Risk Management Handbook, AC 61-98E currency/IPC guidance, AC
91-74B icing guidance), and two eCFR parts (61, 91). Nothing outside this list is
ever fetched — this is the "approved sources only" guarantee from product.md.

A `category` field splits sources into two purposes: `"handbook"`/`"regulation"`/
`"acs"` sources are **student-facing grounding** — they feed the embedded corpus
and can be cited in the app. `"doctrine"` sources (Aviation Instructor's Handbook,
the cancelled-but-still-descriptive FAA Order 8900.2C) are **examiner-facing
only** — see §2.7. Same parser, same manifest, different downstream directory, so
a doctrine document can never accidentally leak into a student citation.

### 2.2 Fetch — `pipeline/download.py`

Downloads each source to `data/raw/` (gitignored, ~400MB) and records a sha256 +
timestamp + URL in `data/sources/manifest.yaml` (committed). The manifest makes the
corpus auditable: every chunk can be traced to exactly which official file it came
from and when. eCFR URLs are resolved dynamically to the latest issue date.

### 2.3 Parse — `pipeline/parse_acs.py` and `pipeline/parse_handbook.py`

Two parsers for two shapes of document:

- **`parse_acs.py`** — the ACS PDFs have machine-readable structure: Areas of
  Operation → Tasks → Elements with codes like `IR.I.A.K1`. The parser
  auto-detects each document's rating prefix (PA/IR/CA) from its own element codes
  rather than hardcoding, walks the lines with regexes for each layout feature
  (task headers, References:, Knowledge:/Risk:/Skills: sections), and emits one
  `AcsDocument` JSON per rating to `data/processed/acs/{source_id}.json`.
  ~1,192 elements each for PA/CA, 338 for IR.

- **`parse_handbook.py`** — everything else. PDFs get word-window chunking
  (~700 words, 100 overlap) with best-effort chapter labels and page ranges, so a
  chunk can later be cited as "IFH Chapter 5, p. 5-12". eCFR XML is chunked by
  regulation subsection: short sections are one chunk; long sections (e.g. §61.57)
  split at their top-level lettered paragraphs `(a) (b) (c)` — because embedding a
  15,000-character section as one vector dilutes it so badly that its own topics
  can't be retrieved (this was a real production bug; see §8).

All parsed output conforms to the Pydantic contracts in `pipeline/schema.py` —
that file is the data dictionary for the whole system.

### 2.4 Tag — `pipeline/tag_acs_links.py`

A coarse keyword-overlap pass that stamps chunks with `related_acs_codes`. It's a
*soft ranking signal* only — retrieval prefers tagged chunks but never requires the
tag (hard-filtering on it caused the §61.57 retrieval failure; see §8).

### 2.5 Embed — `pipeline/embed.py`

Embeds every ACS element and every chunk (~6,600 items) with OpenAI
`text-embedding-3-small` into a local Chroma collection at `data/vectorstore/`.
A content-hash manifest makes re-runs incremental — only changed text re-embeds.
`embed.query()` is the retrieval function used everywhere: semantic top-k with
optional `source_id` / `exclude_source_ids` filters.

`_chunk_items()` globs only `data/processed/handbooks/` and `.../regulations/` —
**not** `.../doctrine/**`. That's the entire enforcement mechanism keeping
doctrine text out of the retrievable/citable corpus: no filter, no runtime check,
just the fact that the embedder never reads that directory.

### 2.6 Question bank — `pipeline/generate_questions.py`

The deterministic-examiner foundation. For each ACS element:

1. **Over-retrieve, then let the model select.** Retrieve the top `RETRIEVE_K=20`
   source chunks for the element (up from a blind top-6) — casting a wide net
   means real grounding for a tangential-but-relevant chunk is usually *in* the
   candidate set; the failure mode this fixes is a bare top-6 forcing
   off-topic chunks into a question just because nothing better was fetched.
2. One `claude-opus-4-8` call (structured output, `messages.parse`, doctrine text
   embedded in the prompt — see §2.7) first lists which of the 20 excerpts are
   genuinely relevant to *this* element (`selected_chunk_ids`), then writes 2-3
   oral-exam questions grounded only in that selection: each with 2-6 **key
   points** (the grading rubric, citing the exact chunk id), 1-3 **follow-up
   probes**, and a difficulty (`basic`/`standard`/`advanced`). The prompt requires
   application/correlation-level questions (scenario-anchored, decode-drills,
   "where would you find X" document-navigation) except where an element is
   inherently definitional.
3. **Deterministic validation, retry on failure:**
   - `selected_chunk_ids ⊆` the actually-retrieved set, and every key point's
     `source_chunk_id ∈ selected_chunk_ids` (two-layer citation discipline — no
     hallucinated selections, no key point citing an excerpt the model itself
     didn't select);
   - answer-leak lint: a question may not share ≥75% of a key point's distinctive
     keywords (words in the element's own text are exempt — a wind-shear question
     may say "wind shear");
   - shape: 1-3 questions, 2-6 key points, ≥1 follow-up.
4. **Judge pass** (new): one `claude-haiku-4-5` call scores what the deterministic
   checks can't — citation *existing* isn't citation *supporting the claim*.
   Per key point: does the cited excerpt actually entail it (any "no" → reject).
   Per question: level-of-learning classification and a 1-5 DPE-plausibility
   score against the doctrine rubric (rote-level on a non-definitional element,
   or plausibility ≤2, → reject). Judge failures feed the same retry loop
   (`MAX_ATTEMPTS_PER_ELEMENT=3`) as the deterministic checks.
5. **Recipe versioning.** `GENERATION_VERSION` is folded into the content-hash
   manifest key, so bumping the generation recipe (prompt, judge, retrieval
   width) cleanly invalidates every cached element without a manual `--force` —
   the next `questions` run regenerates everything under the new recipe.

Output: `data/processed/questions/acs-8c.json` — 1,013 questions covering all 338
IR elements, **committed and hand-editable** (fix a bad question by editing the
JSON; the content-hash manifest won't regenerate an element unless its ACS text
or the recipe version changes). Generation costs ~$20-35 per rating, one-time,
plus a few dollars for the judge pass. The command exits nonzero if any element
lacks coverage; `verify` re-checks structure + coverage + citations.

**Calibration tooling**, for testing prompt/judge changes cheaply before a full
regeneration: `--tasks IR.I.A,IR.III.B` filters `questions` to specific tasks
(~$4-6 for a handful of tasks instead of ~$40-55 for the whole rating), and
`cli questions-export --rating acs-8c [--tasks ...]` renders a markdown review
doc — every question with its key points and **the cited excerpt text inline** —
for a human (or a pilot who's actually taken the checkride) to read side-by-side
with the grounding, rather than cross-referencing ids by hand.

`data/processed/scenarios/acs-8c.json` holds the hand-written mock-oral cross-country
scenarios (see §4.5).

### 2.7 Doctrine layer — the examiner's own spec

The question bank used to have no notion of *how* a checkride oral is supposed to
be conducted — it only had *what* the ACS says a pilot should know. That gap
showed up as a real problem: a domain-expert review (a rated instrument pilot,
checked against two real checkride debriefs) found the bank skewed toward
rote-recall textbook questions, not the application/correlation-level, often
scenario-based questioning the FAA's own examiner guidance calls for.

The fix is a second corpus, deliberately walled off from the student-facing one:

- **Source documents**: the Aviation Instructor's Handbook (levels of learning,
  effective questioning technique) and FAA Order 8900.2C (a cancelled order —
  superseded by 8900.1 — kept anyway as a descriptive practical-test-conduct
  reference), parsed to `data/processed/doctrine/` instead of `handbooks/`. The
  already-embedded ACS Companion Guide (FAA-G-ACS-2) is reused as distillation
  input without a new source entry.
- **Distillation** (`pipeline/distill_doctrine.py`, run via `cli doctrine`): a
  keyword filter (`rote`, `correlation`, `scenario-based`, `plan of action`,
  `examiner`, `open-ended`, ~20 more terms) narrows the doctrine + ACS-companion
  chunks to the ~70 most relevant, then a single `claude-opus-4-8` call distills
  them into `data/processed/doctrine/examiner_doctrine.md` — a ~600-900 word,
  per-bullet-cited reference (e.g. "(aih-9b p.141)") in four sections: Levels of
  Learning & What Evaluators Test, Question Craft, Oral-Exam Conduct, and an
  explicit Anti-Patterns list (no yes/no, closed-ended, puzzle, oversize,
  toss-up, bewilderment, trick, irrelevant, or predictably-patterned questions).
- **Consumption**: `examiner_doctrine.md` is embedded verbatim into the
  generation prompt (style authority for what the model writes) and the judge
  prompt (rubric for what the model scores) in `generate_questions.py`. It is
  never embedded into Chroma and never appears in a student-facing citation —
  see §2.5 for the mechanism that guarantees this.

The two real checkride debriefs that surfaced the original problem live in
`evals/gouge/` (gitignored — real names) rather than feeding generation directly:
two debriefs from one flight school is an anecdote, not a sample, so they're
held out as a **validation** set (a topic-coverage audit script checks the bank
against them) instead of a **generation input**. `evals/gouge_templates/` is the
committed, PII-free toolkit for turning more debriefs and group ground-sessions
into that same structured format — `debrief_template.md` (one per checkride),
`ground_session_worksheet.md` (generated from the live ACS data, one prompt per
real task), `coverage_tracker.md` (standing per-task gap tracker), and
`METHODOLOGY.md` (why this exists, and the one rule that matters: track
who/where/when so the sample stays diverse instead of re-concentrating on one
examiner or school). Once there's enough spread across examiners/regions, this
becomes the input for gouge-derived style few-shots and topic-emphasis weighting
— both deliberately deferred until then.

---

## 3. Backend structure (`api/`)

| File | Role |
|---|---|
| `main.py` | FastAPI app, CORS (env-driven `FRONTEND_ORIGINS`), router registration |
| `db.py` | SQLAlchemy engine/session; normalizes `postgresql://` → `+psycopg` for hosted Postgres |
| `auth.py` | Clerk JWT verification (pure JWKS signature check, no per-request Clerk API call); auto-creates a local `User` row on first sight of a `sub` |
| `models.py` | The four tables — see below |
| `acs_store.py` | In-memory index over `data/processed/acs/*.json`, loaded at import. Task/element codes are globally unique across ratings (`PA.`/`IR.`/`CA.` prefixes), so one flat map serves all three |
| `question_store.py` | Same pattern for the question banks + mock-oral scenarios |
| `session_plan.py` | Plan-of-action builders (see §4.1) |
| `chat_llm.py` | Everything LLM: retrieval context, system prompts, tool definitions, the streaming turn generator (see §4) |
| `progress_service.py` | Readiness math + review queue + next-task recommendation (see §5) |
| `routers/acs.py` | `GET /acs/ratings`, `/acs/areas?rating=`, task/element lookups |
| `routers/chat.py` | Session CRUD + the SSE `respond` endpoint + plan advancement (see §4.4) |
| `routers/progress.py` | `/progress/tasks`, `/progress/review-queue`, `/progress/next` |
| `routers/voice.py` | Whisper STT (`POST /voice/sessions/{id}/transcribe`), TTS (`GET /voice/messages/{id}/audio`, disk-cached, text sanitized before synthesis) |
| `routers/search.py` | Raw semantic search endpoint (debug/utility) |

### Database tables (`api/models.py`)

- **users** — Clerk id ↔ local UUID.
- **chat_sessions** — task_code, mode (`tutor`/`checkride`/`mock_oral`), `plan`
  (JSON: the ordered `[{element_code, question_id}]` plan of action; null = legacy
  improvised flow), `plan_index`, `ended_at`.
- **chat_messages** — role, content, `evaluation` (raw record_progress payload),
  `sources` (resolved citations shown under the reply).
- **element_progress** — one row per (user, element): `best_quality` /
  `last_quality`, `times_addressed`, `points_hit`/`points_total` (best-ever rubric
  ratio), `last_missed_concepts`. This table drives every progress number in the UI.

Migrations live in `alembic/versions/` — the repo convention for NOT NULL additions
is nullable-first → backfill → tighten.

---

## 4. The examiner turn — what happens on one message

This is the heart of the system. `POST /chat/sessions/{id}/respond` in
`routers/chat.py`:

### 4.1 Session creation built the plan

When the session was created, `session_plan.build_plan()` ordered the task's
elements (never-touched first → weakest `best_quality` → stalest) and assigned each
one a bank question (difficulty ramps with the student's best quality on that
element; rotation via `times_addressed % pool` so repeat sessions vary). Ratings
without a bank (PA/CA today) get `plan = null` and fall back to the original
improvise-a-question flow.

### 4.2 Context assembly — `chat_llm.build_context()` + `_plan_block()`

- `build_context(task_code)` embeds the task title + all element texts as a query,
  retrieves top chunks (excluding the ACS corpora themselves — they'd match their
  own query text and crowd out real sources), prefers keyword-tagged chunks
  without requiring the tag, and renders them as `[S1] [S2] ...` blocks. It also
  builds the **source_map**: for each tag, the doc title, page range, a real URL
  (`_source_url`: FAA PDF `#page=N` anchors, friendly eCFR section links), and a
  **locator** — the chunk's own first sentence, extracted deterministically so the
  "search for this" hint can never be hallucinated.
- `_plan_block(session)` appends the plan-of-action assignment: current element,
  the assigned question, its key points (with ids), its follow-up probes, the
  attempt count (computed from persisted messages — the model never self-counts),
  the advancement rule for this mode, and the *next* assigned question so the model
  can transition in the same message when the element completes.

### 4.3 The model call — `chat_llm.stream_turn()`

One `claude-sonnet-5` streaming call with:

- **system** = mode prompt (tutor: instructive; checkride/mock-oral: strict,
  retry-policy-driven, no teaching) + shared rules (never leak answer structure,
  always emit visible text, always cite) + grounding context + plan block.
- **tools** = `record_progress` (elements addressed, overall_quality,
  missed_concepts, key_points_hit/missed, checkride_result) and `cite_sources`
  (which `[S#]` tags the reply actually drew on). Tool calls ride alongside the
  streamed prose — that's how we get streaming text AND structured evaluation from
  a single call.

The function is a Python generator: it yields text deltas for the SSE stream, and
its return value (via `StopIteration.value`) is `(full_text, evaluation, sources)`.

### 4.4 Post-turn bookkeeping — back in `routers/chat.py`

In order:

1. **Sanitize** — key point ids not belonging to the assigned question are dropped
   (hallucination guard).
2. **Persist** both messages (user + assistant with evaluation + resolved sources).
3. **Apply progress** — `progress_service.apply_evaluation()` upserts
   element_progress rows (each element's task derived from its own code, so
   mock-oral evaluations land in the right task buckets).
4. **Advance the plan** — deterministic rule, mirrored word-for-word in the prompt
   so model and backend stay in lockstep: tutor advances on strong/adequate or a
   3rd attempt; checkride/mock-oral advance when `checkride_result` is set.
5. **Complete** — plan exhausted → `ended_at` set, `session_complete: true` in the
   final SSE event (legacy non-plan sessions keep the old percentage rules).

The final `done` SSE event carries message id, evaluation, sources, live task
progress, and the completion flag — the frontend updates everything from that one
event without follow-up fetches.

### 4.5 Mock oral specifics

`session_plan.build_mock_oral_plan()` spans **every Area of Operation**: per area it
picks the student's weakest task and that task's weakest ~3 elements (~24 total).
The system prompt gains a fixed cross-country scenario
(`data/processed/scenarios/acs-8c.json`, chosen deterministically from the session
id) that the examiner opens with and threads questions through. Grading is
checkride-strict; the frontend debrief lists per-element pass/fail.

---

## 5. The readiness model (`api/progress_service.py`)

```
element_score = base × recency
  base    = best-ever points_hit/points_total   (rubric-graded plan sessions)
          | 1.0 if best_quality ∈ {strong, adequate} else 0.0   (fallback)
  recency = 1.0 within 30 days → linear decay → 0.5 floor at 90+ days

task readiness % = mean(element_score over ALL the task's elements) × 100
```

Best-ever (not latest) drives `base` so one bad day never erases demonstrated
knowledge; staleness only ever halves it. `review_queue()` returns touched
elements scoring < 1.0, worst-first, with the missed concepts from the latest
attempt. `next_task()` recommends the lowest-readiness task in the student's
most-recently-active rating.

---

## 6. Frontend (`frontend/app/`)

Next.js App Router + Clerk. `proxy.ts` gates auth (`/`, sign-in/up are public).
All API calls attach `Authorization: Bearer <Clerk session token>`.

- **`dashboard/page.tsx`** (server component) — parallel-fetches ratings, per-rating
  areas, all task progress, sessions, review queue, next-task; hands everything to
  client components: `TaskPicker` (rating tabs, per-task Tutor/Checkride buttons,
  Full Mock Oral button for bank-backed ratings), `ReviewQueue` (weak elements +
  "Continue studying" CTA), `SessionList` (resume/delete with confirm).
- **`chat/[sessionId]/page.tsx`** — the big one. Consumes the SSE stream by hand
  (fetch + ReadableStream, splitting on `\n\n`). Renders streamed text live, then
  swaps in the final message with its quality badge, checkride pass/fail chip, and
  expandable Sources panel (doc title, page, locator hint, external link). Tracks
  the live progress bar from `done` events. Header: progress (click for
  per-element detail), voice toggle, Leave (back to dashboard, session stays
  open), End session (permanent).
- **Voice mode** (inside the chat page) — a state machine
  `speaking → listening → processing → speaking...`: plays the examiner reply
  (TTS), auto-opens the mic, voice-activity detection (RMS threshold on an
  AnalyserNode) auto-sends after ~2.2s of post-speech silence, transcribes via
  Whisper, feeds the same `respond()` path. Two hard-won correctness details: the
  shared `<audio>` element is created inside the button-tap gesture (browser
  autoplay policy), and all audio/mic hardware is torn down on unmount and on mode
  exit (audio must never outlive the page).

---

## 7. Deployment & operations

- **Backend — Railway** (project `acs-llm`: `backend` service + Postgres).
  `Dockerfile` copies `api/`, `pipeline/`, `alembic/`, and `data/processed/` +
  `data/sources/` (NOT raw, NOT vectorstore). `start.sh` runs on every boot:
  `alembic upgrade head` → `python -m pipeline.cli embed` (rebuilds Chroma from the
  committed processed data, ~3-4 min, ~$0.06) → uvicorn. **Every push to `main`
  auto-deploys and pays that boot cost** — a Railway volume for the vectorstore is
  the known follow-up that would remove it.
- **Frontend — Vercel**, deployed via CLI (`cd frontend && vercel deploy --prod --yes`);
  it is *not* git-connected, so pushing to GitHub does NOT update the frontend.
- **Env vars** — backend: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `DATABASE_URL`
  (Railway reference to the Postgres service), `CLERK_ISSUER`, `FRONTEND_ORIGINS`.
  Frontend: Clerk keys + `NEXT_PUBLIC_API_URL` → the Railway domain.
- **Auth caveat** — Clerk is on its **development instance** (`pk_test_`).
  Email sign-in works in production; **Google OAuth does not** (dev instances'
  cross-domain cookie flow breaks on real domains). Fixing it requires a Clerk
  production instance, which requires a custom domain you control.
- **Local dev** — Docker Desktop must be running (Postgres). Backend:
  `uvicorn api.main:app --reload` on :8000. Frontend: `npm run dev` on :3000.
  If the dashboard hangs for minutes, check Docker first (dead-Postgres TCP
  connects hang; the ACS endpoints still respond because they're in-memory).
- **Remote dev** — `.devcontainer/` (Python 3.13 + Node 22 + docker-in-docker)
  makes the repo bootable as a GitHub Codespace: `postCreateCommand` installs
  both dependency sets and copies `.env.example`/`frontend/.env.local.example` to
  their real filenames (secrets still have to be filled in by hand, never
  committed). Ports 8000/3000/5432 auto-forward. See `.devcontainer/README.md`
  for the exact boot sequence and the free-tier core-hour math. For working from
  a machine that isn't a fresh cloud box (e.g. an iPad against your actual
  desktop), a VS Code Remote Tunnel (`code tunnel`) is the zero-setup
  alternative — it reuses your already-configured local environment instead of
  provisioning a new one, at the cost of needing the desktop awake.

### Where the money goes

| What | Key | Cost |
|---|---|---|
| Chat turns (Sonnet 5) | Anthropic | ~fractions of a cent per turn |
| Question-bank generation (Opus) | Anthropic | ~$20-35 per rating, one-time |
| Grading evals (`pytest -m eval`) | Anthropic | ~$0.50/run |
| Embeddings (corpus rebuild per deploy + per-turn queries) | OpenAI | ~$0.06/rebuild, negligible per query |
| Voice (Whisper + TTS) | OpenAI | ~$0.006/min STT; TTS cached per message |

---

## 8. Battle scars — why the code is shaped this way

Real bugs from this project's history that explain non-obvious decisions:

1. **The §61.57 retrieval failure.** Three compounding causes: eCFR sections were
   embedded whole (a 15KB section = a diluted vector), retrieval hard-filtered on
   the coarse keyword tags, and the query used only the 2-word task title. The AI
   answered currency questions from training memory with no citation. Fixes:
   subsection chunking, tags demoted to a soft preference, task+elements query —
   and the ACS corpora excluded from retrieval (they self-matched the query).
2. **Answer-leaking questions.** The improvised examiner asked "walk me through the
   6 approaches / holding / intercepting-tracking requirement" — reciting the
   answer's shape. Now: a prompt rule, plus the generation-time leak lint, plus
   offline lint tests.
3. **Audio outliving the page / never playing.** Browser autoplay policy and
   component lifecycle — see §6 voice mode.
4. **Windows PowerShell corrupting secrets.** A BOM/space snuck into an API key
   piped through PowerShell to Railway; production failed with a Unicode header
   error. Convention since: secrets flow through Python `dotenv_values()` + Bash
   `printf`, never `Get-Content` pipes.
5. **`useEffect` double-invoke in React StrictMode** would double-send the opening
   question — the fetch happens inside a cancellable effect.
6. **The question bank was grounded but not realistic.** Citation-existence
   checks passed on every question, yet a rated instrument pilot judged the bank
   "not what a DPE asks" — and checking two real debriefs confirmed it: whole
   topic areas (chart symbology, weather-product decoding, risk doctrine) had
   zero coverage because their source documents were never ingested, blind
   top-6 retrieval forced tangential chunks into questions, and nothing checked
   whether a citation *entailed* its key point or whether a question tested at
   the level FAA guidance actually calls for. "The chunk id exists" and "the
   chunk supports the claim" are different checks — the first is free, the
   second needs a judge pass. Fixes: §2.6's over-retrieval+selection, the judge
   pass, and §2.7's doctrine layer.

---

## 9. Tests & quality gates

| File | Covers |
|---|---|
| `tests/test_parse_acs.py` | ACS parser structure for all 3 ratings (skips if PDFs unfetched) |
| `tests/test_api.py` | Ratings/areas/task/element endpoints |
| `tests/test_chat_api.py` | Session CRUD, SSE round-trip, delete, auth isolation (plan disabled via fixture for hermeticity) |
| `tests/test_plan_sessions.py` | Plan advancement, retry caps, key-point sanitization, checkride advancement — against a controlled fake bank |
| `tests/test_chat_llm.py` | Prompt assembly, tool parsing, source URLs, rating-aware labels (Anthropic client mocked) |
| `tests/test_progress_api.py` | Readiness math incl. decay boundaries, review queue, next-task |
| `tests/test_question_bank_lint.py` | Bank ids, rubric shape, answer-leak lint over the committed bank |
| `tests/test_generate_questions.py` | `_validate()` selection/citation rules and `_judge_problems()` rejection rules — pure functions, no API calls |
| `tests/test_grading_eval.py` | **`pytest -m eval`** (excluded by default): replays `evals/golden_answers.json` through the real grader; thresholds 85% quality agreement / 75% key-point recall (currently 93% / 100%) |

Run `pytest -q` before any commit; run `pytest -m eval` after touching prompts or
grading logic; run `python -m pipeline.cli verify` after touching pipeline outputs.

---

## 10. Cookbook

- **Regenerate one bad bank question**: edit `data/processed/questions/acs-8c.json`
  directly (it's the source of truth), or delete the element's entry from
  `manifest-acs-8c.json` and re-run `python -m pipeline.cli questions --rating acs-8c`.
- **Generate PA/CA banks**: same command with `--rating acs-6c` / `acs-7b`
  (~$75 each). Everything downstream (plans, mock oral, readiness) lights up
  automatically via `has_question_bank`.
- **Add a new source document**: entry in `pipeline/sources.py` → `fetch` →
  `parse` → `embed --force` → commit `data/processed` changes → push. Use
  category `"doctrine"` instead of `"handbook"` if it's examiner-facing guidance
  rather than student-facing grounding (§2.7) — it changes which directory the
  parser writes to and keeps it out of the embedded corpus automatically.
- **Add a rating**: new ACS `Source` (category `acs`) + mock-oral scenarios file;
  the prefix auto-detection, store, and UI pick it up.
- **Calibrate a question-generation prompt/judge change**: `questions --rating
  acs-8c --tasks IR.I.A,IR.III.B` (cheap, a few tasks) → `questions-export
  --rating acs-8c --tasks ...` → read the markdown doc with excerpts inline →
  iterate. Bump `GENERATION_VERSION` in `generate_questions.py` before the real
  full-rating run so the manifest invalidates cleanly.
- **Re-distill examiner doctrine** (after adding/changing a doctrine source):
  `python -m pipeline.cli doctrine`, then read and edit
  `data/processed/doctrine/examiner_doctrine.md` by hand before anything
  consumes it — it's the sole style authority for generation and judging.
- **Change prompts**: `api/chat_llm.py`; then `pytest -m eval` to catch grading drift.
- **Deploy**: `git push` (backend) **and** `cd frontend && vercel deploy --prod --yes`
  (frontend — not git-connected!).
