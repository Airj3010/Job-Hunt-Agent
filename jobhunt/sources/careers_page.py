"""Generic careers-page scraper built on Playwright, for companies without a public ATS API.

Config example:
  - type: careers_page
    company: Acme
    url: https://acme.com/careers
    link_selector: "a[href*='/careers/']"   # anchors that point at individual job pages
    max_jobs: 40
"""
from __future__ import annotations

import hashlib
from typing import Any
from urllib.parse import urljoin

import httpx
from playwright.async_api import async_playwright

from .base import JobPosting


async def fetch(client: httpx.AsyncClient, cfg: dict[str, Any]) -> list[JobPosting]:
    company, url = cfg["company"], cfg["url"]
    selector = cfg.get("link_selector", "a")
    max_jobs = int(cfg.get("max_jobs", 40))
    jobs: list[JobPosting] = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.goto(url, wait_until="networkidle", timeout=45_000)
            links = await page.eval_on_selector_all(
                selector, "els => els.map(e => ({href: e.href, text: (e.innerText || '').trim()}))"
            )
            seen: set[str] = set()
            for link in links:
                href = urljoin(url, link["href"]).split("#")[0]
                title = " ".join(link["text"].split())
                if not title or href in seen or href.rstrip("/") == url.rstrip("/"):
                    continue
                seen.add(href)
                if len(seen) > max_jobs:
                    break
                detail = await browser.new_page()
                try:
                    await detail.goto(href, wait_until="domcontentloaded", timeout=30_000)
                    body = await detail.inner_text("main") if await detail.query_selector("main") \
                        else await detail.inner_text("body")
                except Exception:
                    body = ""
                finally:
                    await detail.close()
                jobs.append(JobPosting(
                    source="careers_page",
                    company=company,
                    external_id=hashlib.sha1(href.encode()).hexdigest()[:16],
                    title=title.splitlines()[0][:300],
                    location=title.splitlines()[1] if "\n" in link["text"] else "",
                    url=href,
                    apply_url=href,
                    description=body[:20_000],
                ))
        finally:
            await browser.close()
    return jobs
