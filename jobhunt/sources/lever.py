"""Lever public postings API: https://github.com/lever/postings-api"""
from __future__ import annotations

from typing import Any

import httpx

from .base import JobPosting, html_to_text, parse_dt


def parse(payload: list[dict[str, Any]], company: str) -> list[JobPosting]:
    jobs = []
    for j in payload:
        cats = j.get("categories") or {}
        sections = [j.get("descriptionPlain", "")]
        for lst in j.get("lists", []):
            sections.append(f"{lst.get('text', '')}\n{html_to_text(lst.get('content'))}")
        sections.append(j.get("additionalPlain", ""))
        location = cats.get("location", "")
        if j.get("workplaceType") == "remote" and "remote" not in location.lower():
            location = f"{location} (Remote)".strip()
        jobs.append(JobPosting(
            source="lever",
            company=company,
            external_id=j["id"],
            title=j.get("text", ""),
            location=location,
            url=j.get("hostedUrl", ""),
            apply_url=j.get("applyUrl") or f"{j.get('hostedUrl', '')}/apply",
            description="\n\n".join(s for s in sections if s),
            posted_at=parse_dt(j.get("createdAt")),
            raw={"team": cats.get("team"), "commitment": cats.get("commitment")},
            type_hints=[cats["commitment"]] if cats.get("commitment") else [],
        ))
    return jobs


async def fetch(client: httpx.AsyncClient, cfg: dict[str, Any]) -> list[JobPosting]:
    board = cfg["board"]
    r = await client.get(f"https://api.lever.co/v0/postings/{board}", params={"mode": "json"})
    r.raise_for_status()
    return parse(r.json(), cfg.get("company", board))
