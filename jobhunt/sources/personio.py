"""Personio public XML job feed (very common with German startups and Mittelstand).

  - type: personio
    board: personio          # <board>.jobs.personio.de
    company: Personio
    language: de             # optional: de | en
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

import httpx

from .base import JobPosting, html_to_text, parse_dt


def parse(xml_text: str, board: str, company: str) -> list[JobPosting]:
    root = ET.fromstring(xml_text)
    jobs = []
    for p in root.findall("position"):
        pid = (p.findtext("id") or "").strip()
        if not pid:
            continue
        offices = [p.findtext("office") or ""] + [o.text or "" for o in p.findall("additionalOffices/office")]
        offices = [o.strip() for o in offices if o and o.strip()]
        sections = [f"{(d.findtext('name') or '').strip()}\n{html_to_text(d.findtext('value'))}"
                    for d in p.findall("jobDescriptions/jobDescription")]
        hints = [(p.findtext("employmentType") or "").strip(), (p.findtext("seniority") or "").strip()]
        url = f"https://{board}.jobs.personio.de/job/{pid}"
        jobs.append(JobPosting(
            source="personio",
            company=company,
            external_id=pid,
            title=(p.findtext("name") or "").strip(),
            location="; ".join(dict.fromkeys(offices)),
            url=url,
            apply_url=f"{url}/apply",  # the job page only links to the form
            description="\n\n".join(s for s in sections if s.strip()),
            posted_at=parse_dt((p.findtext("createdAt") or "").strip()),
            raw={"department": p.findtext("department"), "schedule": p.findtext("schedule"),
                 "subcompany": p.findtext("subcompany")},
            type_hints=[h for h in hints if h and h not in ("permanent", "experienced", "full-time")],
        ))
    return jobs


async def fetch(client: httpx.AsyncClient, cfg: dict[str, Any]) -> list[JobPosting]:
    board = cfg["board"]
    params = {"language": cfg["language"]} if cfg.get("language") else {}
    r = await client.get(f"https://{board}.jobs.personio.de/xml", params=params)
    r.raise_for_status()
    if "<workzag-jobs" not in r.text[:500]:
        raise ValueError(f"No Personio feed at {board}.jobs.personio.de (check the board slug)")
    return parse(r.text, board, cfg.get("company", board))
