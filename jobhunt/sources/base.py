from __future__ import annotations

import html
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from bs4 import BeautifulSoup


@dataclass
class JobPosting:
    source: str
    company: str
    external_id: str
    title: str
    location: str = ""
    url: str = ""
    apply_url: str = ""
    description: str = ""
    posted_at: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    type_hints: list[str] = field(default_factory=list)  # ATS-provided employment type/seniority


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    text = BeautifulSoup(html.unescape(value), "html.parser").get_text("\n")
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def parse_dt(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):  # epoch milliseconds (Lever)
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
