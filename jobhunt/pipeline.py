"""The daily run: discover -> store -> prefilter -> score -> digest. Plus prefill for chosen jobs."""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sqlalchemy import exists, select, text
from sqlalchemy.orm import Session

from .llm.ratelimit import RateLimiter, is_daily_quota, is_rate_limited, retry_after_seconds
from .llm.scorer import JobScore, build_scorer, score_job
from .config import SearchConfig, Settings
from .db import Application, Job, Run, Score, utcnow
from .classify import LABELS, has_any_type
from .discovery import prefilter, upsert_postings
from .resume import Resume
from .sources import closes_missing, fetch_all, fetch_detail, http_client

log = logging.getLogger(__name__)


def llm_error_message(e: Exception) -> str:
    """The provider's own error text ("Please pass a valid API key"), not just "Error code: 400"."""
    body = getattr(e, "body", None)
    if isinstance(body, list) and body:  # Gemini wraps the error object in a list
        body = body[0]
    if isinstance(body, dict):
        err = body.get("error", body)
        if isinstance(err, dict) and err.get("message"):
            return f"HTTP {getattr(e, 'status_code', '?')}: {err['message']}"
    return str(e)


def is_config_error(e: Exception, msg: str) -> bool:
    """Bad key, no permission or unknown model: retrying other jobs is pointless."""
    status = getattr(e, "status_code", None)
    if status in (401, 403, 404):
        return True
    return status == 400 and any(s in msg.lower() for s in ("api key", "api_key", "model"))


@dataclass
class RunStats:
    sources_ok: int = 0
    sources_failed: list[str] = field(default_factory=list)
    fetched: int = 0
    details_loaded: int = 0
    new_jobs: int = 0
    prefiltered_out: int = 0
    scored: int = 0
    score_errors: int = 0
    new_job_ids: list[int] = field(default_factory=list)


async def discover(session: Session, search: SearchConfig, stats: RunStats) -> list[Job]:
    results = await fetch_all(search.sources)
    new_jobs: list[Job] = []
    for feed, (cfg, res) in results.items():
        if isinstance(res, Exception):
            stats.sources_failed.append(f"{feed} ({res})")
            continue
        stats.sources_ok += 1
        stats.fetched += len(res)
        new_jobs += upsert_postings(session, feed, res, close_missing=closes_missing(cfg))
    session.commit()
    stats.new_jobs = len(new_jobs)
    stats.new_job_ids = [j.id for j in new_jobs]
    return new_jobs


def unscored_jobs(session: Session, resume_hash: str) -> list[Job]:
    has_score = exists().where(Score.job_id == Job.id, Score.resume_hash == resume_hash)
    return list(session.scalars(
        select(Job).where(Job.closed_at.is_(None), ~has_score).order_by(Job.first_seen_at.desc())
    ))


async def load_details(session: Session, jobs: list[Job], stats: RunStats, limit: int = 450,
                       concurrency: int = 6) -> None:
    """Fetch full descriptions for listings that came without one (Arbeitsagentur, SmartRecruiters).

    At most `limit` per run; the rest are picked up by the next run.
    """
    todo = [j for j in jobs if not j.description][:limit]
    if not todo:
        return
    sem = asyncio.Semaphore(concurrency)
    async with http_client() as client:
        async def one(job: Job) -> None:
            async with sem:
                try:
                    res = await fetch_detail(client, job.source, job.external_id, job.raw or {})
                except Exception as e:
                    log.warning("Detail fetch failed for job %s: %s", job.id, e)
                    return
            if res:
                job.description, apply = res
                if apply:
                    job.apply_url = apply
                stats.details_loaded += 1

        await asyncio.gather(*(one(j) for j in todo))
    session.commit()


SCORING_LOCK_KEY = 482_901_337  # any constant; identifies "a scoring run is in progress" in Postgres


async def score_pending(session: Session, settings: Settings, search: SearchConfig, resume: Resume,
                        stats: RunStats, profile: dict | None = None) -> None:
    """Score unscored jobs. Only one run at a time: two would split the provider's rate limit and
    score the same jobs twice (e.g. the 08:00 task starting while a manual run is still going)."""
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        return await _score_pending(session, settings, search, resume, stats, profile)
    with bind.connect() as lock_conn:  # a session-level advisory lock; Postgres frees it if the process dies
        if not lock_conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": SCORING_LOCK_KEY}).scalar():
            log.error("Another scoring run is still in progress; not starting a second one. "
                      "Let it finish (or stop it with Ctrl+C) and run again.")
            return
        try:
            await _score_pending(session, settings, search, resume, stats, profile)
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": SCORING_LOCK_KEY})


async def _score_pending(session: Session, settings: Settings, search: SearchConfig, resume: Resume,
                         stats: RunStats, profile: dict | None = None) -> None:
    f, age = search.filters, search.max_age_days
    # Pass 1: listing fields only (cheap). Pass 2, after loading missing descriptions: text filters too.
    first = []
    for job in unscored_jobs(session, resume.hash):
        if prefilter(job, f, age, check_text=False):
            stats.prefiltered_out += 1
        else:
            first.append(job)
    await load_details(session, first, stats, limit=search.max_scores_per_run * 3)
    candidates = []
    for job in first:
        if prefilter(job, f, age):
            stats.prefiltered_out += 1
        else:
            candidates.append(job)
    # The same ad is often posted once per city: score one copy and reuse the result for the others.
    groups: dict[tuple[str, str], list[Job]] = {}
    for job in candidates:
        groups.setdefault((job.company.strip().lower(), job.title.strip().lower()), []).append(job)
    reps = [g[0] for g in groups.values()][: search.max_scores_per_run]
    if not reps:
        return

    agent = build_scorer(settings.openai_model)
    sem = asyncio.Semaphore(settings.score_concurrency)
    limiter = RateLimiter(settings.llm_rpm)
    halted: list[str] = []  # set once further calls are pointless: bad key/model, or the daily quota is used up
    if settings.llm_rpm:
        log.info("Scoring %d jobs at up to %d requests/minute (about %d min).",
                 len(reps), settings.llm_rpm, -(-len(reps) // settings.llm_rpm))

    def save(rep: Job, res: JobScore) -> None:
        group = groups[(rep.company.strip().lower(), rep.title.strip().lower())]
        done = set(session.scalars(select(Score.job_id).where(
            Score.resume_hash == resume.hash, Score.job_id.in_([j.id for j in group]))))
        for job in group:
            if job.id in done:  # already scored (e.g. by an earlier, interrupted run)
                continue
            session.add(Score(job_id=job.id, resume_hash=resume.hash, score=res.score, verdict=res.verdict,
                              summary=res.summary, matching_skills=res.matching_skills,
                              missing_skills=res.missing_skills, red_flags=res.red_flags,
                              model=settings.openai_model or "sdk-default"))
        session.commit()  # commit as we go: an interrupted run keeps what it already scored
        stats.scored += 1

    async def one(job: Job) -> None:
        async with sem:
            for attempt in range(settings.llm_rate_limit_retries + 1):
                if halted:
                    stats.score_errors += 1
                    return
                await limiter.wait()
                try:
                    res = await score_job(agent, resume.text, job.title, job.company, job.location,
                                          job.description, LABELS[job.job_type.split(",")[0]], profile)
                except Exception as e:  # one bad call shouldn't kill the batch
                    msg = llm_error_message(e)
                    if is_config_error(e, msg):
                        if not halted:
                            halted.append(msg)
                            log.error("LLM provider refused the request: %s. Check JOBHUNT_LLM_API_KEY and "
                                      "JOBHUNT_OPENAI_MODEL in .env. Skipping the rest of the scoring.", msg)
                    elif is_rate_limited(e) and is_daily_quota(msg):
                        if not halted:
                            halted.append(msg)
                            log.error("Daily free quota used up after %d jobs. The rest will be scored on "
                                      "the next run.", stats.scored)
                    elif is_rate_limited(e) and attempt < settings.llm_rate_limit_retries:
                        delay = retry_after_seconds(e, msg)
                        limiter.pause(delay)
                        log.info("Rate limited; waiting %.0fs before retrying job %s.", delay, job.id)
                        continue
                    else:
                        log.warning("Scoring job %s failed: %s", job.id, msg.splitlines()[0])
                    stats.score_errors += 1
                    return
                save(job, res)
                return

    await asyncio.gather(*(one(j) for j in reps))


def ranked_jobs(session: Session, resume_hash: str, min_score: int, only_unapplied: bool = True,
                job_ids: list[int] | None = None, limit: int = 50,
                job_types: list[str] | None = None) -> list[tuple[Job, Score]]:
    q = (select(Job, Score).join(Score, Score.job_id == Job.id)
         .where(Score.resume_hash == resume_hash, Score.score >= min_score, Job.closed_at.is_(None)))
    if only_unapplied:
        q = q.where(~exists().where(Application.job_id == Job.id))
    if job_ids is not None:
        q = q.where(Job.id.in_(job_ids or [-1]))
    q = q.order_by(Score.score.desc())
    if not job_types:
        return list(session.execute(q.limit(limit)).tuples())
    rows = [r for r in session.execute(q).tuples() if has_any_type(r[0].job_type, job_types)]
    return rows[:limit]


def write_digest(reports_dir: Path, stats: RunStats, new_matches: list[tuple[Job, Score]],
                 backlog: list[tuple[Job, Score]]) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"{date.today().isoformat()}.md"
    lines = [f"# Job hunt digest - {date.today():%A %d %b %Y}", "",
             f"Fetched {stats.fetched} postings from {stats.sources_ok} sources; "
             f"{stats.new_jobs} new; scored {stats.scored} (skipped {stats.prefiltered_out} by filters).", ""]
    counts: dict[str, int] = {}
    for job, _ in new_matches + backlog:
        t = job.job_type.split(",")[0]
        counts[t] = counts.get(t, 0) + 1
    if counts:
        lines += ["By type: " + ", ".join(f"{LABELS[t]} {n}" for t, n in sorted(counts.items(), key=lambda x: -x[1])), ""]
    if stats.sources_failed:
        lines += ["**Failed sources:** " + "; ".join(stats.sources_failed), ""]

    def section(title: str, rows: list[tuple[Job, Score]]) -> None:
        lines.extend([f"## {title}", ""])
        if not rows:
            lines.extend(["_None._", ""])
            return
        collapsed: dict[tuple[str, str], list[tuple[Job, Score]]] = {}
        for job, sc in rows:
            collapsed.setdefault((job.company.lower(), job.title.lower()), []).append((job, sc))
        for jt in dict.fromkeys(j.job_type.split(",")[0] for j, _ in rows):
            lines.extend([f"### {LABELS[jt]}", ""])
            for dupes in collapsed.values():
                if dupes[0][0].job_type.split(",")[0] == jt:
                    entry(dupes[0][0], dupes[0][1], [j for j, _ in dupes[1:]])

    def entry(job: Job, sc: Score, others: list[Job]) -> None:
        lines.append(f"#### [{sc.score}] {job.title} - {job.company} (job #{job.id})")
        lines.append(f"{job.location or 'Location n/a'} | [posting]({job.url}) | "
                     f"prefill: `python -m jobhunt prefill {job.id}`")
        if others:
            lines.append("Also posted in: " + "; ".join(f"{o.location.split(',')[0]} (#{o.id})" for o in others))
        lines.append("")
        lines.append(sc.summary)
        if sc.missing_skills:
            lines.append(f"- Gaps: {', '.join(sc.missing_skills)}")
        if sc.red_flags:
            lines.append(f"- Red flags: {', '.join(sc.red_flags)}")
        lines.append("")

    section("New matches today", new_matches)
    section("Still open, not applied (top backlog)", backlog)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


async def run_daily(session: Session, settings: Settings, search: SearchConfig, resume: Resume,
                    profile: dict | None = None) -> tuple[RunStats, Path]:
    run = Run()
    session.add(run)
    session.commit()
    stats = RunStats()
    await discover(session, search, stats)
    await score_pending(session, settings, search, resume, stats, profile)
    types = search.filters.job_types
    new_matches = ranked_jobs(session, resume.hash, search.min_score, job_ids=stats.new_job_ids, job_types=types)
    new_ids = {j.id for j, _ in new_matches}
    backlog = [r for r in ranked_jobs(session, resume.hash, search.min_score, limit=25, job_types=types)
               if r[0].id not in new_ids][:10]
    report = write_digest(settings.reports_dir, stats, new_matches, backlog)
    run.finished_at = utcnow()
    run.stats = {k: v for k, v in stats.__dict__.items() if k != "new_job_ids"}
    session.commit()
    return stats, report


_URL_RX = re.compile(r"(https?://[^\s)\]>\"',]+|www\.[^\s)\]>\"',]+)")
_MAIL_RX = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_CAREER_HINT = re.compile(r"job|karriere|career|bewerb|stellen|recruit|personio|smartrecruiters|greenhouse|lever|workday",
                          re.IGNORECASE)


def application_routes(description: str, page_emails: list[str]) -> tuple[list[str], list[str]]:
    """Career/application links and email addresses mentioned in an ad (for ads without a web form)."""
    links = [u if u.startswith("http") else f"https://{u}" for u in _URL_RX.findall(description or "")]
    links = [u.rstrip(".") for u in links if _CAREER_HINT.search(u) and "mailto" not in u]
    emails = page_emails + _MAIL_RX.findall(description or "")
    return list(dict.fromkeys(links))[:5], list(dict.fromkeys(e.rstrip(".").lower() for e in emails))[:5]


async def prefill(job: Job, settings: Settings, profile: dict, resume: Resume, wait_for_user, ask_user) -> tuple:
    """Open the application in a visible browser, let the agent fill it, then hand over to the user.

    Returns (report | None, actions, answer). report is None when no application form was reached.
    """
    from playwright.async_api import async_playwright

    from .llm.prefiller import build_prefiller, run_prefill
    from .prefill.form import MIN_FIELDS, FormSession, find_application_form, resolve_documents

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            str(settings.browser_profile_dir), headless=False, no_viewport=True)
        try:
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.goto(job.apply_url or job.url, wait_until="domcontentloaded", timeout=60_000)
            found = await find_application_form(page)
            if found["fields"] < MIN_FIELDS:
                links, emails = application_routes(job.description, found["emails"])
                answer = (await asyncio.to_thread(ask_user, links, emails)).strip()
                if answer.lower() in ("k", "skip"):
                    return None, [], "k"
                page = ctx.pages[-1]  # you may have opened the form in a new tab
                if answer.startswith("http"):
                    await page.goto(answer, wait_until="domcontentloaded", timeout=60_000)
                found = await find_application_form(page)
                if found["fields"] < MIN_FIELDS:
                    return None, [], "p"
            page = found["page"]
            form = FormSession(page=page, resume_path=resume.path)
            form.documents = resolve_documents(profile)
            report = await run_prefill(build_prefiller(settings.openai_model), form, profile,
                                       resume.text, job.title, job.company, job.description)
            answer = await asyncio.to_thread(wait_for_user, report)
        finally:
            await ctx.close()
    return report, form.actions, answer
