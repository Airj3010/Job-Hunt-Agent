"""Store fetched postings (dedupe, track closed roles) and apply cheap pre-filters before scoring."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .classify import classify, has_any_type
from .config import Filters
from .db import Job, as_utc, utcnow
from .geo import location_terms
from .sources import JobPosting


def upsert_postings(session: Session, feed: str, postings: list[JobPosting], close_missing: bool = True,
                    now: datetime | None = None) -> list[Job]:
    """Insert new postings, refresh seen ones, and (for complete feeds) close jobs that vanished.

    Returns the newly inserted jobs.
    """
    now = now or utcnow()
    unique: dict[tuple[str, str], JobPosting] = {}
    for p in postings:
        unique.setdefault((p.source, p.external_id), p)
    existing: dict[tuple[str, str], Job] = {}
    for source in {k[0] for k in unique}:
        ids = [k[1] for k in unique if k[0] == source]
        for i in range(0, len(ids), 500):
            for j in session.scalars(select(Job).where(Job.source == source, Job.external_id.in_(ids[i:i + 500]))):
                existing[(j.source, j.external_id)] = j

    new_jobs: list[Job] = []
    for key, p in unique.items():
        job = existing.get(key)
        if job is None:
            job = Job(source=p.source, external_id=p.external_id, first_seen_at=now)
            session.add(job)
            new_jobs.append(job)
        job.feed, job.company, job.title, job.location, job.url = feed, p.company, p.title, p.location, p.url
        # Listing APIs without descriptions must not wipe a description fetched earlier.
        job.description = p.description or job.description or ""
        if p.apply_url and (p.description or not job.apply_url):
            job.apply_url = p.apply_url
        job.posted_at, job.raw = p.posted_at, p.raw
        job.job_type = ",".join(classify(p.title, p.type_hints))
        job.last_seen_at, job.closed_at = now, None
    if close_missing:
        for job in session.scalars(select(Job).where(Job.feed == feed, Job.closed_at.is_(None))):
            if (job.source, job.external_id) not in unique:
                job.closed_at = now
    session.flush()
    return new_jobs


def _contains_any(text: str, needles: list[str]) -> bool:
    """Whole-word, case-insensitive match (so "india" doesn't match "Indiana")."""
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.IGNORECASE) for n in needles)


def prefilter(job: Job, filters: Filters, max_age_days: int, now: datetime | None = None,
              check_text: bool = True) -> str | None:
    """Return a rejection reason, or None if the job should go to the LLM scorer.

    check_text=False skips the description-based checks (for listings whose description isn't loaded yet).
    """
    now = now or utcnow()
    if filters.job_types and not has_any_type(job.job_type, filters.job_types):
        return "job type"
    if filters.title_include and not _contains_any(job.title, filters.title_include):
        return "title not in include list"
    if filters.title_exclude and _contains_any(job.title, filters.title_exclude):
        return "title excluded"
    places = location_terms(filters.countries, filters.locations)
    if places and not _contains_any(job.location or "", places):
        return "location"
    if check_text and filters.keywords and not _contains_any(f"{job.title} {job.description or ''}", filters.keywords):
        return "keywords"
    if check_text and filters.description_exclude and _contains_any(job.description or "", filters.description_exclude):
        return "description excluded"
    posted = as_utc(job.posted_at)
    if max_age_days and posted and now - posted > timedelta(days=max_age_days):
        return "too old"
    return None
