"""Single entrypoint for the FAA data pipeline.

Usage:
    python -m pipeline.cli fetch [source_id ...]   # download approved sources
    python -m pipeline.cli parse                   # parse/chunk everything downloaded
    python -m pipeline.cli verify                  # structural validation of processed output
    python -m pipeline.cli all                      # fetch + parse + tag + verify
    python -m pipeline.cli embed [--force]          # embed corpus into the Chroma vector store
    python -m pipeline.cli query TEXT [-k N]        # smoke-test retrieval
"""
from __future__ import annotations

import sys

import click

from pipeline import download, embed as embed_mod, parse_acs, parse_handbook, tag_acs_links, verify as verify_mod
from pipeline.sources import SOURCES

# FAA text contains Unicode punctuation (minus signs, section symbols, etc.) that
# the default Windows console code page (cp1252) can't encode; force UTF-8 so
# `query`/`parse` output doesn't crash mid-run on Windows.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")


@click.group()
def cli():
    pass


@cli.command()
@click.argument("source_ids", nargs=-1)
def fetch(source_ids: tuple[str, ...]):
    """Download approved sources to data/raw/ (all sources if none given)."""
    results = download.fetch_all(list(source_ids) or None)
    for source_id, status in results.items():
        click.echo(f"{source_id}: {status}")
    if any(status.startswith("FAILED") for status in results.values()):
        sys.exit(1)


@cli.command()
def parse():
    """Parse the ACS PDF and chunk every handbook/regulation source."""
    for doc in parse_acs.run():
        click.echo(f"{doc.source_id}: {sum(len(a.tasks) for a in doc.areas)} tasks parsed")
    for source in SOURCES:
        if source.parser in ("handbook", "ecfr"):
            chunked = parse_handbook.run(source.id)
            click.echo(f"{source.id}: {len(chunked.chunks)} chunks")
    tag_results = tag_acs_links.run()
    for source_id, count in tag_results.items():
        click.echo(f"{source_id}: {count} chunks tagged with ACS codes")


@cli.command()
def verify():
    """Re-check manifest checksums and validate processed output structure."""
    ok = verify_mod.run()
    sys.exit(0 if ok else 1)


@cli.command(name="all")
@click.pass_context
def run_all(ctx: click.Context):
    """fetch + parse + verify, in order."""
    ctx.invoke(fetch)
    ctx.invoke(parse)
    ctx.invoke(verify)


@cli.command()
@click.option("--force", is_flag=True, help="Re-embed everything, ignoring the content-hash cache.")
def embed(force: bool):
    """Embed every ACS element and chunk into the local Chroma vector store."""
    stats = embed_mod.run(force=force)
    click.echo(
        f"total items: {stats['total_items']} | "
        f"embedded this run: {stats['embedded_this_run']} | "
        f"skipped (unchanged): {stats['skipped_unchanged']}"
    )


@cli.command()
@click.option("--rating", default="acs-8c", help="Rating (ACS source id) to generate a question bank for.")
@click.option("--force", is_flag=True, help="Regenerate every element, ignoring the content-hash manifest.")
@click.option("--concurrency", default=6, help="Parallel generation calls.")
@click.option("--tasks", default=None, help="Comma-separated task codes for a calibration batch (e.g. IR.I.A,IR.III.B).")
def questions(rating: str, force: bool, concurrency: int, tasks: str | None):
    """Generate the per-element question bank + grading rubrics (uses the Claude API)."""
    from pipeline import generate_questions

    task_list = [t.strip() for t in tasks.split(",")] if tasks else None
    stats = generate_questions.run(rating, force=force, concurrency=concurrency, tasks=task_list)
    click.echo(
        f"{stats['rating']}: {stats['questions_total']} questions in bank; scope coverage "
        f"{stats['elements_total'] - len(stats['missing_elements'])}/{stats['elements_total']} elements "
        f"({stats['generated_this_run']} elements generated this run)"
    )
    if stats["missing_elements"]:
        click.echo(f"MISSING coverage for {len(stats['missing_elements'])} elements:")
        for code in stats["missing_elements"][:20]:
            click.echo(f"  - {code}")
        sys.exit(1)


@cli.command(name="questions-export")
@click.option("--rating", default="acs-8c")
@click.option("--tasks", default=None, help="Comma-separated task codes to export (default: whole bank).")
@click.option("--out", default=None, help="Output markdown path (default question_review_{rating}.md).")
def questions_export(rating: str, tasks: str | None, out: str | None):
    """Export the bank (or a task subset) to a review markdown doc with grounding excerpts inline."""
    from pipeline import generate_questions

    task_list = [t.strip() for t in tasks.split(",")] if tasks else None
    path = generate_questions.export_markdown(rating, tasks=task_list, out_path=out)
    click.echo(f"wrote {path}")


@cli.command()
def doctrine():
    """Distill examiner doctrine (AIH, 8900.2C, ACS Companion) into examiner_doctrine.md (uses the Claude API, ~$1)."""
    from pipeline import distill_doctrine

    path = distill_doctrine.run()
    click.echo(f"wrote {path}\nREVIEW IT before generating questions -- it is the style authority.")


@cli.command(name="parse-poh")
@click.argument("aircraft_ids", nargs=-1)
def parse_poh_cmd(aircraft_ids: tuple[str, ...]):
    """Chunk the local aircraft POH PDFs (data/raw/aircraft/) into
    data/local_only/poh_raw/ -- transient, gitignored, never embedded or served.
    Requires the source PDFs to already be on this machine."""
    from pipeline import parse_poh

    ids = list(aircraft_ids) or [a.id for a in parse_poh.AIRCRAFT_SOURCES]
    for aircraft_id in ids:
        doc = parse_poh.run(aircraft_id)
        click.echo(f"{aircraft_id}: {len(doc.chunks)} chunks (local-only, not committed)")


@cli.command(name="distill-aircraft")
@click.argument("aircraft_ids", nargs=-1)
def distill_aircraft_cmd(aircraft_ids: tuple[str, ...]):
    """Distill parsed POH chunks into data/processed/aircraft/*.json -- restated
    facts/procedures in the app's own words (uses the Claude API, ~$1-2/aircraft).
    REVIEW the output before it's committed or consumed by anything else."""
    from pipeline import distill_aircraft

    ids = list(aircraft_ids) or [a.id for a in distill_aircraft.AIRCRAFT_SOURCES]
    for aircraft_id in ids:
        avionics = distill_aircraft.AVIONICS_BY_ID[aircraft_id]
        display_name = distill_aircraft.DISPLAY_NAME_BY_ID[aircraft_id]
        profile = distill_aircraft.run(aircraft_id, avionics=avionics, display_name=display_name)
        click.echo(
            f"{aircraft_id}: {sum(len(t.facts) for t in profile.topics)} facts across "
            f"{len(profile.topics)} topics -- wrote data/processed/aircraft/{aircraft_id}.json\n"
            "REVIEW IT before it's used anywhere."
        )


@cli.command(name="placeholder-questions")
@click.argument("ratings", nargs=-1)
def placeholder_questions_cmd(ratings: tuple[str, ...]):
    """Write structural-only placeholder question banks (data/processed/
    questions_placeholder/) for ratings without a real bank yet -- schema-valid,
    clearly-marked non-content, never loaded by api.question_store, so real
    sessions are unaffected. Free, no API calls. Default: acs-6c, acs-7b."""
    from pipeline import placeholder_questions

    ids = list(ratings) or ["acs-6c", "acs-7b"]
    for rating in ids:
        bank = placeholder_questions.run(rating)
        click.echo(
            f"{rating}: {len(bank.questions)} placeholder questions -- "
            f"data/processed/questions_placeholder/{rating}.json (structural only, not live)"
        )


@cli.command(name="query")
@click.argument("text")
@click.option("-k", default=5, help="Number of results to return.")
@click.option("--source-id", default=None, help="Filter results to one source id (e.g. acs-8c).")
def query_cmd(text: str, k: int, source_id: str | None):
    """Smoke-test retrieval against the vector store."""
    hits = embed_mod.query(text, k=k, source_id=source_id)
    for hit in hits:
        meta = hit["metadata"]
        snippet = hit["text"][:160].replace("\n", " ")
        click.echo(f"[{hit['distance']:.3f}] {hit['id']} ({meta.get('doc_title')})")
        click.echo(f"    {snippet}")


if __name__ == "__main__":
    cli()
