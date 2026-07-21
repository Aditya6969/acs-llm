# Gouge collection methodology

Why this exists, what "done" looks like, and how the three worksheets in this folder
fit together. Read this once before a ground session.

## The problem we're solving

The question bank (`data/processed/questions/`) is generated from the ACS + official FAA
handbooks. That grounds every question in a real source, but it doesn't guarantee the
questions *feel like a real oral* -- an audit against two checkride debriefs found the
bank skewed toward textbook comprehension questions and under-weighted the topics real
examiners actually hammer (currency, safety pilots, alternate minimums, icing, chart
symbology). Two debriefs from one school isn't a sample, it's an anecdote. This folder is
how we turn "anecdote" into "sample" -- and it stays useful as an ongoing practice, not a
one-time cleanup.

## The checkride philosophy, in plain terms

We distilled the FAA's own doctrine on how oral exams are supposed to be conducted into
`data/processed/doctrine/examiner_doctrine.md` (worth skimming once). The short version,
useful to keep in your head during a ground session:

- **Four levels of learning**: rote (recall), understanding, application, correlation.
  Examiners are directed to test at application/correlation -- put you in a situation and
  make you use the knowledge, not recite it back.
- **Scenario-based, not quiz-based.** A real question usually has a "why" (a flight you're
  planning) attached, not a bare "what is X."
- **The oral runs off a plan of action** covering every Area of Operation, with the
  examiner probing weak answers via follow-ups rather than just marking wrong and moving on.
- **The FAA explicitly warns against** yes/no questions, trick questions, puzzle questions
  (multiple traps stacked), and questions whose answer isn't findable in an actual
  reference. If a remembered question felt like a "gotcha" with no real answer, it's worth
  writing down as-is -- but flag it, because it may be an examiner quirk, not the norm.

Knowing this doesn't mean editing what people remember to fit the theory -- write down
what was actually asked. The value of comparing it against doctrine is noticing *where*
real orals diverge from the FAA's own guidance (some do), which is itself useful signal.

## The three documents, and when to use each

1. **`debrief_template.md`** -- fill out ONE COPY per checkride, ideally right after it
   (memory fades fast). This replaces free-text writeups like the two we started with --
   same content, structured so it's directly comparable across debriefs instead of
   needing to be re-read and manually parsed every time.
2. **`ground_session_worksheet.md`** -- for a group sit-down. Organized by the *real* ACS
   Area of Operation / Task structure (generated straight from the ACS data, not
   hand-typed, so it can't drift from what the app actually tests). Walk it task by task;
   whoever has a story for that task tells it, someone transcribes. This is where you
   pool institutional memory that no single debrief captures -- "oh, every DPE in this
   region always asks about X here."
3. **`coverage_tracker.md`** -- the standing checklist, one row per task. Update it as
   debriefs and sessions come in so gaps are visible at a glance instead of requiring
   someone to remember what we do and don't have.

## The one rule that matters most: track provenance

Every entry should carry **who/where/when** it came from (examiner name or initials,
region, date) even in an informal group session. Not for anyone's sake individually --
for the group's sake collectively. If every entry traces back to one examiner or one
flight school, we've just rebuilt the same small, biased sample we started with, no
matter how much material we collect. The goal is coverage *across* examiners and regions.
If your group only has access to one examiner's pattern, that's still useful -- just
labeled honestly, so it's weighted correctly later instead of treated as universal truth.

## What happens to this material afterward

Filled-in debriefs and worksheets go in `evals/gouge/` (gitignored -- they'll have real
names, don't get committed to the repo). They are **not** fed directly into question
generation as few-shot examples yet -- that was deliberately deferred until there's
enough volume and spread across examiners to trust as a style prior rather than
overfitting to a handful of accounts. Right now they serve two purposes: (1) a topic-
coverage audit (does the bank have *any* grounding for what's actually asked?) and (2)
eventually, once there's real breadth, informing question style and topic emphasis
directly. More material always helps; there's no such thing as gathering too much here.
