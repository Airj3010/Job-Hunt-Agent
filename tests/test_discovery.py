from datetime import datetime, timedelta, timezone

from jobhunt.config import Filters
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from jobhunt.db import Base, Job, Score
from jobhunt.discovery import prefilter, upsert_postings
from jobhunt.pipeline import ranked_jobs, unscored_jobs
from jobhunt.sources import JobPosting

NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)


def make_session():
    engine = create_engine("sqlite://")  # fresh in-memory DB per test
    Base.metadata.create_all(engine)
    return Session(engine, expire_on_commit=False)


def posting(eid, title="Backend Engineer", source="greenhouse", company="Acme", description="python"):
    return JobPosting(source=source, company=company, external_id=eid, title=title, location="Remote",
                      description=description)


def test_upsert_dedupes_and_closes_missing():
    s = make_session()
    new = upsert_postings(s, "greenhouse:acme", [posting("1"), posting("2"), posting("2")], now=NOW)
    assert len(new) == 2
    new = upsert_postings(s, "greenhouse:acme", [posting("2", "Senior Backend Engineer"), posting("3")],
                          now=NOW + timedelta(days=1))
    assert [j.external_id for j in new] == ["3"]
    jobs = {j.external_id: j for j in s.query(Job)}
    assert jobs["1"].closed_at is not None
    assert jobs["2"].title == "Senior Backend Engineer" and jobs["2"].closed_at is None
    # a closed job that reappears is reopened
    upsert_postings(s, "greenhouse:acme", [posting("1")], now=NOW + timedelta(days=2))
    assert s.query(Job).filter_by(external_id="1").one().closed_at is None


def test_aggregator_feed_mixes_companies_and_keeps_details():
    s = make_session()
    ba = [posting("R1", "Masterarbeit KI", "arbeitsagentur", "Bosch", ""),
          posting("R2", "Praktikum Software", "arbeitsagentur", "Siemens", "")]
    assert len(upsert_postings(s, "arbeitsagentur:q1", ba, close_missing=False, now=NOW)) == 2
    job = s.query(Job).filter_by(external_id="R1").one()
    assert job.job_type == "thesis" and job.company == "Bosch"
    job.description = "loaded detail"
    # Same postings again (second run, or a second overlapping query): no duplicates, detail kept,
    # and a feed that doesn't list R2 doesn't close it.
    assert upsert_postings(s, "arbeitsagentur:q2", ba[:1], close_missing=False, now=NOW) == []
    assert s.query(Job).count() == 2
    assert s.query(Job).filter_by(external_id="R1").one().description == "loaded detail"
    assert s.query(Job).filter_by(external_id="R2").one().closed_at is None


def test_scoring_queue_and_ranking():
    s = make_session()
    upsert_postings(s, "greenhouse:acme", [posting("1"), posting("2")], now=NOW)
    j1, j2 = s.query(Job).order_by(Job.external_id).all()
    s.add(Score(job_id=j1.id, resume_hash="h", score=88, verdict="strong"))
    s.add(Score(job_id=j2.id, resume_hash="old", score=90, verdict="strong"))
    s.commit()
    assert [j.id for j in unscored_jobs(s, "h")] == [j2.id]  # resume change => rescore
    assert [j.id for j, _ in ranked_jobs(s, "h", 70)] == [j1.id]
    assert ranked_jobs(s, "h", 70, job_ids=[]) == []


def test_prefilter_types_germany_keywords():
    f = Filters(job_types=["thesis", "internship"], countries=["germany"], keywords=["informatik", "python"])
    ok = Job(title="Masterarbeit Software", job_type="thesis", location="München", description="Python, ML")
    assert prefilter(ok, f, 45, now=NOW) is None
    trainee = Job(title="Trainee IT", job_type="graduate_trainee", location="Berlin", description="python")
    assert prefilter(trainee, f, 45, now=NOW) == "job type"
    assert prefilter(Job(title="Praktikum", job_type="internship", location="Indianapolis, IN", description="python"),
                     f, 45, now=NOW) == "location"
    assert prefilter(Job(title="Praktikum", job_type="internship,thesis", location="Stuttgart, BW, Germany",
                         description="Marketing"), f, 45, now=NOW) == "keywords"
    # description not loaded yet: text checks are deferred
    assert prefilter(Job(title="Praktikum", job_type="internship", location="Köln", description=""),
                     f, 45, now=NOW, check_text=False) is None
    assert prefilter(Job(title="Praktikum", job_type="internship", location="Rio de Janeiro", description="python"),
                     f, 45, now=NOW) == "location"


def test_prefilter():
    f = Filters(title_include=["engineer"], title_exclude=["intern"], locations=["remote", "india"])
    job = Job(title="Software Engineer", location="Remote, US", description="", posted_at=NOW - timedelta(days=3))
    assert prefilter(job, f, 21, now=NOW) is None
    assert prefilter(Job(title="Engineering Intern", location="Remote", description=""), f, 21, now=NOW)
    assert prefilter(Job(title="Engineer", location="London", description=""), f, 21, now=NOW) == "location"
    assert prefilter(Job(title="Engineer", location="Indiana", description=""), f, 21, now=NOW) == "location"
    old = Job(title="Engineer", location="India", description="", posted_at=NOW - timedelta(days=60))
    assert prefilter(old, f, 21, now=NOW) == "too old"


def test_duplicate_ads_scored_once(monkeypatch):
    import asyncio

    from jobhunt import pipeline
    from jobhunt.config import SearchConfig, Settings
    from jobhunt.llm.scorer import JobScore
    from jobhunt.resume import Resume

    s = make_session()
    ads = [JobPosting(source="arbeitsagentur", company="CHECK24", external_id=f"R{i}", title="Trainee IT",
                      location=city, description="python") for i, city in enumerate(["Berlin", "München", "Köln"])]
    thesis = posting("X1", "Masterarbeit KI", "arbeitsagentur", "Bosch", "python")
    thesis.location = "Stuttgart, Baden-Württemberg, Deutschland"
    ads.append(thesis)
    upsert_postings(s, "arbeitsagentur:q", ads, close_missing=False, now=NOW)
    calls = []

    async def fake_score(agent, resume_text, title, *a, **k):
        calls.append(title)
        return JobScore(score=80, verdict="strong", summary="ok", matching_skills=[], missing_skills=[], red_flags=[])

    monkeypatch.setattr(pipeline, "score_job", fake_score)
    monkeypatch.setattr(pipeline, "build_scorer", lambda model: None)
    stats = pipeline.RunStats()
    search = SearchConfig(max_age_days=0, filters=Filters(countries=["germany"]))
    asyncio.run(pipeline.score_pending(s, Settings(), search, Resume(path=None, text="r" * 300), stats))
    assert sorted(calls) == ["Masterarbeit KI", "Trainee IT"]
    assert s.query(Score).count() == 4
    rows = pipeline.ranked_jobs(s, Resume(path=None, text="r" * 300).hash, 70, job_types=["thesis"])
    assert [j.title for j, _ in rows] == ["Masterarbeit KI"]
