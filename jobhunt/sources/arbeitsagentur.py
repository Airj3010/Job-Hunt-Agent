"""Bundesagentur für Arbeit Jobsuche API: Germany's largest job board (all employers, incl. thesis/Praktikum).

Search is a query feed, not a company board:
  - type: arbeitsagentur
    name: "Masterarbeit Informatik"     # feed label
    query: "Masterarbeit Informatik"    # 'was'
    where: "Deutschland"                # 'wo': a city, PLZ or Deutschland
    radius_km: 50                       # 'umkreis' (only with a city)
    offer_type: job                     # job | internship_trainee | apprenticeship
    published_within_days: 30
    max_results: 200

Search results carry no description; fetch_detail() loads it for jobs that pass the pre-filter.
"""
from __future__ import annotations

import base64
from typing import Any

import httpx

from .base import JobPosting, parse_dt

BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
HEADERS = {"X-API-Key": "jobboerse-jobsuche"}  # public key used by the BA's own web app
OFFER_TYPES = {"job": 1, "self_employed": 2, "apprenticeship": 4, "internship_trainee": 34}
CLOSES_MISSING = False  # a query feed is not a complete list of anyone's jobs
PAGE_SIZE = 50


def _location(item: dict[str, Any]) -> str:
    places = []
    for loc in item.get("stellenlokationen") or []:
        a = loc.get("adresse") or {}
        parts = [a.get("ort"), a.get("region"), a.get("land")]
        parts = [(x.replace("_", "-").title() if x.isupper() else x) for x in parts if x]
        place = ", ".join(dict.fromkeys(parts))  # "Hamburg, Hamburg" -> "Hamburg"
        if place and place not in places:
            places.append(place)
    if item.get("homeofficemoeglich"):
        places.append("Homeoffice möglich")
    return "; ".join(places)[:480]


def detail_url(refnr: str) -> str:
    return f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"


def parse(payload: dict[str, Any]) -> list[JobPosting]:
    jobs = []
    for it in payload.get("ergebnisliste", []):
        refnr = it.get("referenznummer")
        if not refnr:
            continue
        hints = [it.get("stellenangebotsart", "")] + ([it["hauptberuf"]] if it.get("hauptberuf") else [])
        jobs.append(JobPosting(
            source="arbeitsagentur",
            company=it.get("firma", "") or "Unbekannt",
            external_id=refnr,
            title=it.get("stellenangebotsTitel", ""),
            location=_location(it),
            url=detail_url(refnr),
            apply_url=detail_url(refnr),
            description="",
            posted_at=parse_dt((it.get("veroeffentlichungszeitraum") or {}).get("von") or it.get("datumErsteVeroeffentlichung")),
            raw={"hauptberuf": it.get("hauptberuf"), "angebotsart": it.get("stellenangebotsart"),
                 "start": (it.get("eintrittszeitraum") or {}).get("von"), "befristung_monate": it.get("befristungInMonaten")},
            type_hints=[h for h in hints if h == "PRAKTIKUM_TRAINEE"],
        ))
    return jobs


async def fetch(client: httpx.AsyncClient, cfg: dict[str, Any]) -> list[JobPosting]:
    params: dict[str, Any] = {"was": cfg["query"], "size": PAGE_SIZE}
    if cfg.get("where"):
        params["wo"] = cfg["where"]
        if cfg.get("radius_km"):
            params["umkreis"] = int(cfg["radius_km"])
    if cfg.get("offer_type"):
        params["angebotsart"] = OFFER_TYPES[cfg["offer_type"]]
    if cfg.get("published_within_days"):
        params["veroeffentlichtseit"] = min(100, int(cfg["published_within_days"]))
    max_results = int(cfg.get("max_results", 200))
    jobs: list[JobPosting] = []
    page = 1
    while len(jobs) < max_results:
        r = await client.get(f"{BASE}/pc/v6/jobs", params={**params, "page": page}, headers=HEADERS)
        r.raise_for_status()
        data = r.json()
        batch = parse(data)
        jobs += batch
        if len(batch) < PAGE_SIZE or len(jobs) >= int(data.get("maxErgebnisse") or 0):
            break
        page += 1
    return jobs[:max_results]


async def fetch_detail(client: httpx.AsyncClient, external_id: str) -> tuple[str, str | None]:
    """Return (description, external apply url or None)."""
    token = base64.b64encode(external_id.encode()).decode()
    r = await client.get(f"{BASE}/pc/v4/jobdetails/{token}", headers=HEADERS)
    r.raise_for_status()
    d = r.json()
    desc = d.get("stellenangebotsBeschreibung") or ""
    extras = [f"Hauptberuf: {d['hauptberuf']}" if d.get("hauptberuf") else "",
              f"Vertragsdauer: {d.get('vertragsdauer')}" + (f" ({d['befristungInMonaten']} Monate)" if d.get("befristungInMonaten") else "")
              if d.get("vertragsdauer") else ""]
    apply = d.get("externeUrl") or None
    if apply and not apply.startswith("http"):
        apply = "https://" + apply
    return "\n".join([desc, *[e for e in extras if e]]).strip(), apply
