from __future__ import annotations

import asyncio
import logging
import sys

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select

from .classify import JOB_TYPES, LABELS
from .config import load_profile, load_search, settings
from .db import Application, Job, get_sessionmaker, init_db, utcnow
from .resume import load_resume

app = typer.Typer(help="Job hunt agent: discover roles, score them against your resume, prefill applications.",
                  no_args_is_help=True)
console = Console()

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())  # Playwright needs subprocesses


def _session():
    return get_sessionmaker(settings.database_url)()


def _optional_profile() -> dict | None:
    try:
        return load_profile(settings.profile_path)
    except FileNotFoundError:
        return None


def _refresh_report(s, resume_hash: str | None = None) -> None:
    """Rebuild reports/jobs.html so it always shows the latest jobs and application statuses."""
    from .report import write_report

    try:
        rh = resume_hash or load_resume(settings.resume_path).hash
        path = write_report(s, settings.reports_dir, rh, load_search(settings.search_path).min_score)
        console.print(f"All jobs: [bold]{path.resolve()}[/bold]")
    except Exception as e:  # the page is a convenience; never fail a run over it
        console.print(f"[yellow]Could not update jobs.html: {e}[/yellow]")


def _check_types(types: list[str] | None) -> list[str]:
    bad = [t for t in types or [] if t not in JOB_TYPES]
    if bad:
        raise typer.BadParameter(f"unknown type(s) {bad}; choose from {', '.join(JOB_TYPES)}")
    return types or []


TYPE_HELP = "Role type filter, repeatable: " + ", ".join(JOB_TYPES)


@app.callback()
def main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("jobhunt").setLevel(logging.INFO)  # our own progress notes (rate-limit waits) always show
    from .llm.provider import configure_llm

    configure_llm(settings)


@app.command("init-db")
def init_db_cmd() -> None:
    """Create the database tables."""
    init_db(settings.database_url)
    console.print("[green]Database ready.[/green]")


@app.command()
def discover() -> None:
    """Fetch postings from all sources and store new ones (no scoring)."""
    from .pipeline import RunStats, discover as _discover

    init_db(settings.database_url)
    stats = RunStats()
    with _session() as s:
        asyncio.run(_discover(s, load_search(settings.search_path), stats))
    console.print(f"Fetched {stats.fetched}, new {stats.new_jobs}, failed sources: {stats.sources_failed or 'none'}")


@app.command()
def score() -> None:
    """Score every open, unscored job that passes the filters."""
    from .pipeline import RunStats, score_pending

    stats = RunStats()
    with _session() as s:
        resume = load_resume(settings.resume_path)
        asyncio.run(score_pending(s, settings, load_search(settings.search_path), resume, stats, _optional_profile()))
        console.print(f"Scored {stats.scored}, filtered out {stats.prefiltered_out}, errors {stats.score_errors}")
        _refresh_report(s, resume.hash)


@app.command("run-daily")
def run_daily_cmd() -> None:
    """Morning run: discover, score, and write today's digest to reports/."""
    from .pipeline import run_daily

    init_db(settings.database_url)
    search = load_search(settings.search_path)
    resume = load_resume(settings.resume_path)
    with _session() as s:
        stats, report = asyncio.run(run_daily(s, settings, search, resume, _optional_profile()))
        console.print(f"New jobs: {stats.new_jobs}, scored: {stats.scored}, errors: {stats.score_errors}")
        console.print(f"Digest: [bold]{report}[/bold]")
        _refresh_report(s, resume.hash)


@app.command("list")
def list_cmd(min_score: int = typer.Option(None, help="Defaults to min_score in search.yaml"),
             job_type: list[str] = typer.Option(None, "--type", "-t", help=TYPE_HELP),
             include_applied: bool = False, limit: int = 30) -> None:
    """Show the best open matches, e.g. `list --type thesis --type internship`."""
    types = _check_types(job_type)
    from .pipeline import ranked_jobs

    search = load_search(settings.search_path)
    resume = load_resume(settings.resume_path)
    with _session() as s:
        rows = ranked_jobs(s, resume.hash, search.min_score if min_score is None else min_score,
                           only_unapplied=not include_applied, limit=limit, job_types=types)
        table = Table("id", "score", "type", "title", "company", "location", "first seen")
        for job, sc in rows:
            table.add_row(str(job.id), str(sc.score), job.job_type.replace("_", " "), job.title, job.company,
                          (job.location or "")[:40], f"{job.first_seen_at:%Y-%m-%d}")
    console.print(table)


@app.command()
def prefill(job_ids: list[int] = typer.Argument(None, help="Job ids to prefill"),
            top: int = typer.Option(0, help="Prefill the N best unapplied matches instead"),
            job_type: list[str] = typer.Option(None, "--type", "-t", help=TYPE_HELP + " (with --top)")) -> None:
    """Open each application in a browser, fill it with the agent, then you review and submit."""
    types = _check_types(job_type)
    from .pipeline import prefill as _prefill, ranked_jobs

    search = load_search(settings.search_path)
    resume = load_resume(settings.resume_path)
    profile = load_profile(settings.profile_path)
    with _session() as s:
        if top:
            jobs = [j for j, _ in ranked_jobs(s, resume.hash, search.min_score, limit=top, job_types=types)]
        else:
            jobs = [j for j in (s.get(Job, i) for i in job_ids or []) if j]
        if not jobs:
            console.print("[yellow]No jobs to prefill.[/yellow]")
            raise typer.Exit()

        def wait_for_user(report) -> str:
            console.print("[green]Filled:[/green] " + ", ".join(report.filled))
            if report.drafted_answers:
                console.print("[cyan]Drafted (review these):[/cyan] " + ", ".join(report.drafted_answers))
            if report.needs_human:
                console.print("[yellow]Needs you:[/yellow] " + ", ".join(report.needs_human))
            if report.notes:
                console.print(f"Notes: {report.notes}")
            return typer.prompt("Review in the browser and submit there yourself. Then: "
                                "[s]ubmitted / [p]repared, not sent / [k] skip this job", default="p")

        def ask_user(links: list[str], emails: list[str]) -> str:
            console.print("[yellow]No application form found on this page.[/yellow]")
            if links:
                console.print("Links in the ad that may lead to the form:")
                for link in links:
                    console.print(f"  {link}")
            if emails:
                console.print("This employer takes applications by email: " + ", ".join(emails))
            return typer.prompt("Open the form in the browser window and press Enter, paste its URL, "
                                "or type k to skip", default="", show_default=False)

        for job in jobs:
            console.rule(f"#{job.id} {job.title} - {job.company} [{LABELS[job.job_type.split(',')[0]]}]")
            report, actions, answer = asyncio.run(_prefill(job, settings, profile, resume, wait_for_user, ask_user))
            status = {"s": "submitted", "k": "skipped"}.get(answer.strip().lower()[:1], "prefilled")
            appl = job.application or Application(job_id=job.id)
            if report is None:
                if status != "skipped":
                    console.print("[yellow]Still no form; nothing was filled. Apply manually (see the ad).[/yellow]")
                    status = "skipped"
                appl.status, appl.notes, appl.updated_at = status, "no web application form reached", utcnow()
                s.add(appl)
                s.commit()
                continue
            appl.status, appl.filled_fields, appl.needs_human = status, report.filled, report.needs_human
            appl.actions, appl.notes, appl.updated_at = actions, report.notes, utcnow()
            s.add(appl)
            s.commit()
            console.print(f"Marked job #{job.id} as {status}.")
        _refresh_report(s, resume.hash)


@app.command()
def mark(job_id: int, status: str = typer.Argument(..., help="submitted | prefilled | skipped")) -> None:
    """Record an application status by hand (e.g. you applied elsewhere)."""
    if status not in {"submitted", "prefilled", "skipped"}:
        raise typer.BadParameter("status must be submitted, prefilled or skipped")
    with _session() as s:
        job = s.get(Job, job_id)
        if job is None:
            raise typer.BadParameter(f"No job {job_id}")
        appl = s.scalar(select(Application).where(Application.job_id == job_id)) or Application(job_id=job_id)
        appl.status, appl.updated_at = status, utcnow()
        s.add(appl)
        s.commit()
        console.print(f"Job #{job_id} -> {status}")
        _refresh_report(s)


@app.command()
def report(open_browser: bool = typer.Option(True, "--open/--no-open", help="Open the page in your browser")) -> None:
    """Rebuild reports/jobs.html (all scored jobs, filters, Apply links) and open it."""
    import webbrowser

    with _session() as s:
        _refresh_report(s)
    path = (settings.reports_dir / "jobs.html").resolve()
    if open_browser and path.exists():
        webbrowser.open(path.as_uri())


@app.command("types")
def types_cmd() -> None:
    """Count open jobs per role type (what the --type filter can select)."""
    from sqlalchemy import func

    with _session() as s:
        rows = s.execute(select(Job.job_type, func.count()).where(Job.closed_at.is_(None))
                         .group_by(Job.job_type).order_by(func.count().desc())).all()
    table = Table("type tags", "open jobs")
    for jt, n in rows:
        table.add_row(jt, str(n))
    console.print(table)
