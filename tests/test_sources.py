from jobhunt.sources import ashby, greenhouse, lever
from jobhunt.sources.base import html_to_text, parse_dt


def test_greenhouse_parse():
    payload = {"jobs": [{
        "id": 123, "title": "Backend Engineer", "location": {"name": "Remote - India"},
        "absolute_url": "https://boards.greenhouse.io/acme/jobs/123",
        "content": "&lt;p&gt;Build &lt;b&gt;APIs&lt;/b&gt;&lt;/p&gt;",
        "first_published": "2026-12-01T10:00:00-05:00", "departments": [{"name": "Eng"}],
    }]}
    [job] = greenhouse.parse(payload, "acme", "Acme")
    assert job.external_id == "123" and job.company == "Acme"
    assert job.description == "Build\nAPIs"
    assert job.apply_url.endswith("for=acme&token=123")
    assert job.posted_at.utcoffset().total_seconds() == -5 * 3600


def test_lever_parse_remote_and_lists():
    payload = [{
        "id": "abc", "text": "SDE II", "categories": {"location": "Bengaluru", "team": "Core"},
        "hostedUrl": "https://jobs.lever.co/acme/abc", "applyUrl": "https://jobs.lever.co/acme/abc/apply",
        "descriptionPlain": "Intro", "lists": [{"text": "Requirements", "content": "<li>Python</li>"}],
        "workplaceType": "remote", "createdAt": 1764547200000,
    }]
    [job] = lever.parse(payload, "Acme")
    assert job.location == "Bengaluru (Remote)"
    assert "Requirements\nPython" in job.description
    assert job.posted_at.year == 2025


def test_ashby_parse_skips_unlisted():
    payload = {"jobs": [
        {"id": "1", "title": "ML Engineer", "location": "SF", "isRemote": True, "jobUrl": "https://jobs.ashbyhq.com/a/1",
         "descriptionPlain": "Do ML", "publishedAt": "2026-11-30T00:00:00Z"},
        {"id": "2", "title": "Hidden", "isListed": False},
    ]}
    jobs = ashby.parse(payload, "A")
    assert [j.external_id for j in jobs] == ["1"]
    assert jobs[0].apply_url == "https://jobs.ashbyhq.com/a/1/application"
    assert jobs[0].location == "SF (Remote)"


def test_helpers():
    assert html_to_text(None) == ""
    assert parse_dt("not a date") is None
    assert parse_dt("2026-01-01T00:00:00Z").tzinfo is not None
