"""PostgreSQL storage (SQLAlchemy 2.0). Also runs on SQLite for tests."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, create_engine, inspect, select, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "jobs"
    # Posting ids are unique per ATS/board API, and aggregators (Arbeitsagentur) mix many companies.
    __table_args__ = (Index("uq_job_source_ext", "source", "external_id", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    feed: Mapped[str] = mapped_column(String(300), default="", index=True)  # which configured source found it
    # Comma-separated role tags, most specific first: thesis, phd, working_student, internship, ...
    job_type: Mapped[str] = mapped_column(String(100), default="other", index=True)
    company: Mapped[str] = mapped_column(String(200), index=True)
    external_id: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(500))
    location: Mapped[str] = mapped_column(String(500), default="")
    url: Mapped[str] = mapped_column(Text, default="")
    apply_url: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)

    scores: Mapped[list["Score"]] = relationship(back_populates="job", cascade="all, delete-orphan")
    application: Mapped["Application | None"] = relationship(back_populates="job", uselist=False)


class Score(Base):
    __tablename__ = "scores"
    __table_args__ = (UniqueConstraint("job_id", "resume_hash", name="uq_score_job_resume"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    resume_hash: Mapped[str] = mapped_column(String(64))
    score: Mapped[int] = mapped_column(Integer, index=True)
    verdict: Mapped[str] = mapped_column(String(16))
    summary: Mapped[str] = mapped_column(Text, default="")
    matching_skills: Mapped[list[str]] = mapped_column(JSONType, default=list)
    missing_skills: Mapped[list[str]] = mapped_column(JSONType, default=list)
    red_flags: Mapped[list[str]] = mapped_column(JSONType, default=list)
    model: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    job: Mapped[Job] = relationship(back_populates="scores")


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), unique=True)
    # prefilled | submitted | skipped
    status: Mapped[str] = mapped_column(String(16), index=True)
    filled_fields: Mapped[list[str]] = mapped_column(JSONType, default=list)
    needs_human: Mapped[list[str]] = mapped_column(JSONType, default=list)
    actions: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    job: Mapped[Job] = relationship(back_populates="application")


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stats: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)


_sessionmakers: dict[str, sessionmaker[Session]] = {}


def get_sessionmaker(url: str) -> sessionmaker[Session]:
    if url not in _sessionmakers:
        engine = create_engine(url, pool_pre_ping=True, future=True)
        _sessionmakers[url] = sessionmaker(engine, expire_on_commit=False)
    return _sessionmakers[url]


def init_db(url: str) -> None:
    engine = get_sessionmaker(url).kw["bind"]
    _migrate(engine)
    Base.metadata.create_all(engine)


def _migrate(engine) -> None:
    """Tiny in-place migrations for databases created by earlier versions (no Alembic needed yet)."""
    insp = inspect(engine)
    if not insp.has_table("jobs"):
        return
    cols = {c["name"] for c in insp.get_columns("jobs")}
    with engine.begin() as conn:
        if "feed" not in cols:
            conn.execute(text("ALTER TABLE jobs ADD COLUMN feed VARCHAR(300) DEFAULT ''"))
            conn.execute(text("UPDATE jobs SET feed = source || ':' || company"))
        if "job_type" not in cols:
            conn.execute(text("ALTER TABLE jobs ADD COLUMN job_type VARCHAR(100) DEFAULT 'other'"))
        if engine.dialect.name == "postgresql":
            conn.execute(text("ALTER TABLE jobs DROP CONSTRAINT IF EXISTS uq_job_identity"))


def latest_score(session: Session, job_id: int, resume_hash: str) -> Score | None:
    return session.scalar(select(Score).where(Score.job_id == job_id, Score.resume_hash == resume_hash))
