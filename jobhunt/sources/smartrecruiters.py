"""SmartRecruiters public postings API (Bosch, Continental, Delivery Hero, ... use it).

  - type: smartrecruiters
    board: BoschGroup        # company identifier in jobs.smartrecruiters.com/<board>
    company: Bosch
    country: de              # optional ISO country filter
    query: ""                # optional keyword filter (e.g. "Abschlussarbeit")
    max_results: 500
"""
from __future__ import annotations

from typing import Any

import httpx

from .base import JobPosting, html_to_text, parse_dt

API = "https://api.smartrecruiters.com/v1/companies/{board}/postings"
PAGE = 100


def parse(payload: dict[str, Any], board: str, company: str) -> list[JobPosting]:
    jobs = []
    for j in payload.get("content", []):
        loc = j.get("location") or {}
        location = loc.get("fullLocation") or ", ".join(x for x in (loc.get("city"), loc.get("country", "").upper()) if x)
        if loc.get("remote") and "remote" not in location.lower():
            location += " (Remote)"
        hints = [(j.get("typeOfEmployment") or {}).get("id", ""), (j.get("experienceLevel") or {}).get("id", "")]
        jobs.append(JobPosting(
            source="smartrecruiters",
            company=company,
            external_id=str(j["id"]),
            title=j.get("name", ""),
            location=location,
            url=f"https://jobs.smartrecruiters.com/{board}/{j['id']}",
            apply_url=f"https://jobs.smartrecruiters.com/{board}/{j['id']}",
            description="",
            posted_at=parse_dt(j.get("releasedDate")),
            raw={"board": board, "function": (j.get("function") or {}).get("label"), "language": (j.get("language") or {}).get("code")},
            type_hints=[h for h in hints if h and h != "not_applicable"],
        ))
    return jobs


async def fetch(client: httpx.AsyncClient, cfg: dict[str, Any]) -> list[JobPosting]:
    board = cfg["board"]
    params: dict[str, Any] = {"limit": PAGE}
    if cfg.get("country"):
        params["country"] = cfg["country"]
    if cfg.get("query"):
        params["q"] = cfg["query"]
    max_results = int(cfg.get("max_results", 500))
    jobs: list[JobPosting] = []
    offset = 0
    while len(jobs) < max_results:
        r = await client.get(API.format(board=board), params={**params, "offset": offset})
        r.raise_for_status()
        data = r.json()
        batch = parse(data, board, cfg.get("company", board))
        jobs += batch
        offset += PAGE
        if not batch or offset >= int(data.get("totalFound") or 0):
            break
    return jobs[:max_results]


def closes_missing(cfg: dict[str, Any]) -> bool:
    return not cfg.get("query")  # a keyword-filtered feed isn't the company's full list


async def fetch_detail(client: httpx.AsyncClient, external_id: str, raw: dict[str, Any]) -> tuple[str, str | None]:
    r = await client.get(f"{API.format(board=raw['board'])}/{external_id}")
    r.raise_for_status()
    d = r.json()
    sections = (d.get("jobAd") or {}).get("sections") or {}
    parts = [f"{sec.get('title', '')}\n{html_to_text(sec.get('text'))}"
             for key, sec in sections.items() if key != "companyDescription" and sec.get("text")]
    return "\n\n".join(parts), d.get("applyUrl")
