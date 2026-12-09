from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

import httpx

from . import arbeitsagentur, ashby, careers_page, greenhouse, lever, personio, smartrecruiters
from .base import JobPosting

log = logging.getLogger(__name__)

Fetcher = Callable[[httpx.AsyncClient, dict[str, Any]], Awaitable[list[JobPosting]]]

MODULES = {
    "greenhouse": greenhouse,
    "lever": lever,
    "ashby": ashby,
    "smartrecruiters": smartrecruiters,
    "personio": personio,
    "arbeitsagentur": arbeitsagentur,
    "careers_page": careers_page,
}
FETCHERS: dict[str, Fetcher] = {name: mod.fetch for name, mod in MODULES.items()}


def feed_key(cfg: dict[str, Any]) -> str:
    """Stable id of one configured source entry, e.g. 'greenhouse:celonis' or 'arbeitsagentur:Masterarbeit Informatik'."""
    label = cfg.get("name") or cfg.get("board") or cfg.get("company") or cfg.get("query") or cfg.get("url", "")
    return f"{cfg['type']}:{label}"


def closes_missing(cfg: dict[str, Any]) -> bool:
    """Whether postings absent from this feed's latest fetch should be marked closed."""
    mod = MODULES.get(cfg.get("type", ""))
    if mod is None:
        return False
    if hasattr(mod, "closes_missing"):
        return mod.closes_missing(cfg)
    return getattr(mod, "CLOSES_MISSING", True)


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": "jobhunt-agent/0.2"})


async def fetch_all(sources: list[dict[str, Any]]) -> dict[str, tuple[dict[str, Any], list[JobPosting] | Exception]]:
    """Fetch every configured source concurrently. A failing source never sinks the run."""
    async with http_client() as client:
        async def one(cfg: dict[str, Any]) -> list[JobPosting]:
            fetcher = FETCHERS.get(cfg.get("type", ""))
            if fetcher is None:
                raise ValueError(f"Unknown source type {cfg.get('type')!r}")
            return await fetcher(client, cfg)

        results = await asyncio.gather(*(one(c) for c in sources), return_exceptions=True)
    out: dict[str, tuple[dict[str, Any], list[JobPosting] | Exception]] = {}
    for cfg, res in zip(sources, results):
        if isinstance(res, BaseException) and not isinstance(res, Exception):
            raise res
        if isinstance(res, Exception):
            log.warning("Source %s failed: %s", feed_key(cfg), res)
        out[feed_key(cfg)] = (cfg, res)
    return out


async def fetch_detail(client: httpx.AsyncClient, source: str, external_id: str,
                       raw: dict[str, Any]) -> tuple[str, str | None] | None:
    """Load the full description for sources whose listings omit it. None if the source has no detail call."""
    if source == "arbeitsagentur":
        return await arbeitsagentur.fetch_detail(client, external_id)
    if source == "smartrecruiters":
        return await smartrecruiters.fetch_detail(client, external_id, raw)
    return None


__all__ = ["JobPosting", "FETCHERS", "fetch_all", "fetch_detail", "feed_key", "closes_missing", "http_client"]
