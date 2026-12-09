import csv
import json
import re
from datetime import timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from jobhunt.db import Application, Base, Job, Score, utcnow
from jobhunt.report import write_report


def _session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(engine)()


def test_jobs_page_lists_scored_jobs_with_apply_links(tmp_path):
    s = _session()
    now = utcnow()
    old = now - timedelta(days=5)
    jobs = [
        Job(source="x", external_id="1", company="Bosch", title="Masterarbeit KI", location="Stuttgart",
            url="https://jobs.example/1", apply_url="https://apply.example/1", job_type="thesis",
            first_seen_at=now),
        Job(source="x", external_id="2", company="Bosch", title="Masterarbeit KI", location="Leipzig",
            url="https://jobs.example/2", job_type="thesis", first_seen_at=old),
        Job(source="x", external_id="3", company="Evil </script><b>Co", title="Praktikum", location="Berlin",
            url="javascript:alert(1)", job_type="internship", first_seen_at=old),
        Job(source="x", external_id="4", company="Gone", title="Closed role", job_type="internship",
            url="https://jobs.example/4", closed_at=now),
        Job(source="x", external_id="5", company="Unscored", title="No score yet", job_type="thesis"),
    ]
    s.add_all(jobs)
    s.flush()
    for j, sc in zip(jobs[:4], [80, 60, 40, 90]):
        s.add(Score(job_id=j.id, resume_hash="h", score=sc, verdict="good", summary=f"summary {sc}",
                    matching_skills=["Python"], missing_skills=["German"], red_flags=[]))
    s.add(Application(job_id=jobs[2].id, status="submitted"))
    s.commit()

    path = write_report(s, tmp_path, "h", 65, now=now)
    html = path.read_text(encoding="utf-8")
    payload = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1)
    data = json.loads(payload)
    rows = {j["title"]: j for j in data["jobs"]}

    assert set(rows) == {"Masterarbeit KI", "Praktikum"}          # closed and unscored jobs left out
    top = rows["Masterarbeit KI"]                                   # two cities collapsed into one entry
    assert top["score"] == 80 and top["new"] is True
    assert top["apply_url"] == "https://apply.example/1"
    assert [a["location"] for a in top["also"]] == ["Leipzig"]
    bad = rows["Praktikum"]
    assert bad["apply_url"] == "" and bad["posting_url"] == ""     # non-http links are dropped
    assert bad["status"] == "submitted"
    assert "</script><b>" not in payload                            # ad text can't break out of the script tag
    assert data["min_score"] == 65

    with (tmp_path / "jobs.csv").open(encoding="utf-8-sig") as f:
        out = list(csv.DictReader(f))
    assert [r["title"] for r in out] == ["Masterarbeit KI", "Praktikum"]
    assert out[0]["apply_url"] == "https://apply.example/1"
