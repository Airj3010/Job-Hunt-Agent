"""Greenhouse public job board API: https://developers.greenhouse.io/job-board.html"""
from __future__ import annotations

from typing import Any

import httpx

from .base import JobPosting, html_to_text, parse_dt


def parse(payload: dict[str, Any], board: str, company: str) -> list[JobPosting]:
    jobs = []
    for j in payload.get("jobs", []):
        jid = str(j["id"])
        jobs.append(JobPosting(
            source="greenhouse",
            company=company,
            external_id=jid,
            title=j.get("title", ""),
            location=(j.get("location") or {}).get("name", ""),
            url=j.get("absolute_url", ""),
            # The embed URL always serves the bare application form, even when the
            # company's careers site wraps Greenhouse in its own page.
            apply_url=f"https://job-boards.greenhouse.io/embed/job_app?for={board}&token={jid}",
            description=html_to_text(j.get("content")),
            posted_at=parse_dt(j.get("first_published") or j.get("updated_at")),
            raw={"departments": [d.get("name") for d in j.get("departments", [])], "updated_at": j.get("updated_at")},
        ))
    return jobs


async def fetch(client: httpx.AsyncClient, cfg: dict[str, Any]) -> list[JobPosting]:
    board = cfg["board"]
    r = await client.get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", params={"content": "true"})
    r.raise_for_status()
    return parse(r.json(), board, cfg.get("company", board))
