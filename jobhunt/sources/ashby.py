"""Ashby public job posting API: https://developers.ashbyhq.com/docs/public-job-posting-api"""
from __future__ import annotations

from typing import Any

import httpx

from .base import JobPosting, html_to_text, parse_dt


def parse(payload: dict[str, Any], company: str) -> list[JobPosting]:
    jobs = []
    for j in payload.get("jobs", []):
        if j.get("isListed") is False:
            continue
        location = j.get("location", "") or ""
        if j.get("isRemote") and "remote" not in location.lower():
            location = f"{location} (Remote)".strip()
        job_url = j.get("jobUrl", "")
        jobs.append(JobPosting(
            source="ashby",
            company=company,
            external_id=j["id"],
            title=j.get("title", ""),
            location=location,
            url=job_url,
            apply_url=j.get("applyUrl") or (f"{job_url}/application" if job_url else ""),
            description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
            posted_at=parse_dt(j.get("publishedAt")),
            raw={"department": j.get("department"), "team": j.get("team"),
                 "employmentType": j.get("employmentType")},
            type_hints=[j["employmentType"]] if j.get("employmentType") else [],
        ))
    return jobs


async def fetch(client: httpx.AsyncClient, cfg: dict[str, Any]) -> list[JobPosting]:
    board = cfg["board"]
    r = await client.get(f"https://api.ashbyhq.com/posting-api/job-board/{board}",
                         params={"includeCompensation": "true"})
    r.raise_for_status()
    return parse(r.json(), cfg.get("company", board))
