"""One always-current page of every scored job: reports/jobs.html (plus jobs.csv for Excel).

Rebuilt after run-daily, score, prefill and mark, so opening the same file each morning shows the latest jobs.
"""
from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .classify import LABELS
from .db import Application, Job, Score, as_utc, utcnow

NEW_WINDOW = timedelta(hours=36)  # "new" = first seen since roughly yesterday's run


def _link(u: str | None) -> str:
    u = (u or "").strip()
    return u if u.lower().startswith(("http://", "https://")) else ""


def collect(session: Session, resume_hash: str, now: datetime | None = None) -> list[dict]:
    """Open, scored jobs, one entry per (company, title); copies in other cities listed under it."""
    now = now or utcnow()
    rows = session.execute(
        select(Job, Score, Application.status)
        .join(Score, Score.job_id == Job.id)
        .outerjoin(Application, Application.job_id == Job.id)
        .where(Score.resume_hash == resume_hash, Job.closed_at.is_(None))
        .order_by(Score.score.desc(), Job.first_seen_at.desc())
    ).all()
    groups: dict[tuple[str, str], dict] = {}
    for job, sc, status in rows:
        key = (job.company.strip().lower(), job.title.strip().lower())
        if key in groups:  # sorted best-first, so the first copy is the one shown
            g = groups[key]
            g["also"].append({"id": job.id, "location": job.location or ""})
            g["status"] = g["status"] or (status or "")
            continue
        first_seen = as_utc(job.first_seen_at)
        jt = job.job_type.split(",")[0] if job.job_type else "other"
        groups[key] = {
            "id": job.id,
            "score": sc.score,
            "verdict": sc.verdict,
            "type": jt,
            "type_label": LABELS.get(jt, jt),
            "title": job.title,
            "company": job.company,
            "location": job.location or "",
            "posted": as_utc(job.posted_at).date().isoformat() if job.posted_at else "",
            "first_seen": first_seen.date().isoformat() if first_seen else "",
            "new": bool(first_seen and now - first_seen <= NEW_WINDOW),
            "posting_url": _link(job.url),
            "apply_url": _link(job.apply_url) or _link(job.url),
            "summary": sc.summary or "",
            "matching": list(sc.matching_skills or []),
            "missing": list(sc.missing_skills or []),
            "red_flags": list(sc.red_flags or []),
            "status": status or "",
            "also": [],
        }
    return list(groups.values())


def _write_atomic(path: Path, text: str, encoding: str = "utf-8") -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding=encoding)
    os.replace(tmp, path)  # the page never appears half-written, even if it's open in a browser


def write_csv(path: Path, jobs: list[dict]) -> None:
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8-sig") as f:  # BOM so Excel reads umlauts correctly
        w = csv.writer(f)
        w.writerow(["id", "score", "verdict", "type", "title", "company", "location", "first_seen", "new",
                    "status", "apply_url", "posting_url", "summary", "missing_skills", "red_flags"])
        for j in jobs:
            w.writerow([j["id"], j["score"], j["verdict"], j["type_label"], j["title"], j["company"], j["location"],
                        j["first_seen"], "yes" if j["new"] else "", j["status"], j["apply_url"], j["posting_url"],
                        j["summary"], "; ".join(j["missing"]), "; ".join(j["red_flags"])])
    os.replace(tmp, path)


def write_report(session: Session, reports_dir: Path, resume_hash: str, min_score: int,
                 now: datetime | None = None) -> Path:
    now = now or utcnow()
    jobs = collect(session, resume_hash, now)
    reports_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "generated": now.astimezone().strftime("%a %d %b %Y, %H:%M"),
        "min_score": min_score,
        "types": [{"key": k, "label": v} for k, v in LABELS.items() if any(j["type"] == k for j in jobs)],
        "jobs": jobs,
    }
    # Escape "</" so text from job ads can never close the <script> tag.
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    path = reports_dir / "jobs.html"
    _write_atomic(path, PAGE.replace("__DATA__", payload))
    write_csv(reports_dir / "jobs.csv", jobs)
    return path


PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Job hunt - all jobs</title>
<style>
  :root { --bg:#f6f7f9; --card:#fff; --ink:#1d2330; --muted:#667085; --line:#e4e7ec; --accent:#2557d6;
          --good:#127a4a; --goodbg:#e3f5ec; --mid:#8a5a00; --midbg:#fdf1d8; --low:#a12d2d; --lowbg:#fbe5e5; }
  * { box-sizing: border-box; }
  body { margin:0; font:15px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; background:var(--bg); color:var(--ink); }
  header { position:sticky; top:0; z-index:5; background:var(--card); border-bottom:1px solid var(--line); padding:14px 20px 10px; }
  h1 { font-size:20px; margin:0 0 2px; }
  .sub { color:var(--muted); font-size:13px; }
  .controls { display:flex; flex-wrap:wrap; gap:8px 14px; align-items:center; margin-top:10px; }
  .controls input[type=search] { padding:7px 10px; border:1px solid var(--line); border-radius:8px; min-width:240px; font:inherit; }
  .controls select { padding:6px 8px; border:1px solid var(--line); border-radius:8px; font:inherit; background:#fff; }
  .chips { display:flex; flex-wrap:wrap; gap:6px; }
  .chip { border:1px solid var(--line); background:#fff; border-radius:999px; padding:4px 11px; cursor:pointer; font:inherit; font-size:13px; }
  .chip.on { background:var(--accent); border-color:var(--accent); color:#fff; }
  label.tg { font-size:13px; color:var(--muted); display:flex; gap:5px; align-items:center; cursor:pointer; }
  main { max-width:1100px; margin:0 auto; padding:14px 20px 60px; }
  .count { color:var(--muted); font-size:13px; margin:2px 0 10px; }
  .job { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:12px 14px; margin-bottom:10px;
         display:grid; grid-template-columns:56px 1fr auto; gap:4px 14px; align-items:start; }
  .score { grid-row:span 2; font-weight:700; font-size:20px; text-align:center; border-radius:10px; padding:8px 0; }
  .s-good { background:var(--goodbg); color:var(--good); } .s-mid { background:var(--midbg); color:var(--mid); }
  .s-low { background:var(--lowbg); color:var(--low); }
  .title { font-weight:600; font-size:16px; }
  .title a { color:inherit; text-decoration:none; } .title a:hover { text-decoration:underline; }
  .meta { color:var(--muted); font-size:13px; }
  .tag { display:inline-block; font-size:11px; font-weight:600; border-radius:6px; padding:1px 6px; margin-left:6px; vertical-align:2px; }
  .t-new { background:#e0ebff; color:var(--accent); } .t-st { background:#eceef2; color:#444; }
  .actions { grid-row:span 2; display:flex; flex-direction:column; gap:6px; align-items:stretch; }
  .btn { display:inline-block; text-align:center; padding:7px 14px; border-radius:8px; font-weight:600; font-size:13px;
         text-decoration:none; border:1px solid var(--accent); }
  .btn.apply { background:var(--accent); color:#fff; } .btn.ghost { color:var(--accent); background:#fff; cursor:pointer; font:inherit; font-size:13px; font-weight:600; }
  .btn.off { border-color:var(--line); color:var(--muted); background:#f2f4f7; pointer-events:none; }
  .summary { grid-column:2 / 3; font-size:14px; }
  details { grid-column:1 / -1; font-size:14px; margin-top:2px; }
  summary { cursor:pointer; color:var(--accent); font-size:13px; }
  .kv { margin:6px 0 0 0; } .kv b { display:inline-block; min-width:110px; color:var(--muted); font-weight:600; }
  code { background:#f2f4f7; padding:2px 6px; border-radius:5px; font-size:12.5px; }
  .empty { text-align:center; color:var(--muted); padding:40px; }
  @media (max-width:700px) { .job { grid-template-columns:48px 1fr; } .actions { grid-column:1 / -1; grid-row:auto; flex-direction:row; } }
</style>
</head>
<body>
<header>
  <h1>Job hunt - all scored jobs</h1>
  <div class="sub" id="sub"></div>
  <div class="controls">
    <input type="search" id="q" placeholder="Search title, company, city, skills...">
    <div class="chips" id="types"></div>
    <select id="min"></select>
    <select id="sort"><option value="score">Best score first</option><option value="new">Newest first</option></select>
    <label class="tg"><input type="checkbox" id="onlyNew"> New only</label>
    <label class="tg"><input type="checkbox" id="hideDone" checked> Hide applied / skipped</label>
  </div>
</header>
<main>
  <div class="count" id="count"></div>
  <div id="list"></div>
</main>
<script id="data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const $ = id => document.getElementById(id);
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') n.className = v; else if (k === 'text') n.textContent = v; else n.setAttribute(k, v);
  }
  for (const k of kids) if (k) n.append(k);
  return n;
};
const STATUS = { prefilled: 'prefilled', submitted: 'applied', skipped: 'skipped' };
const state = { types: new Set(), q: '', min: D.min_score, sort: 'score', onlyNew: false, hideDone: true };

const newCount = D.jobs.filter(j => j.new).length;
$('sub').textContent = `Updated ${D.generated} · ${D.jobs.length} jobs · ${newCount} new (found in the last 36 h)`;

// Type chips (none selected = all types)
const chipsBox = $('types');
const allChip = el('button', { class: 'chip on', text: 'All types' });
chipsBox.append(allChip);
allChip.onclick = () => { state.types.clear(); syncChips(); render(); };
for (const t of D.types) {
  const n = D.jobs.filter(j => j.type === t.key).length;
  const c = el('button', { class: 'chip', text: `${t.label} (${n})` });
  c.dataset.key = t.key;
  c.onclick = () => { state.types.has(t.key) ? state.types.delete(t.key) : state.types.add(t.key); syncChips(); render(); };
  chipsBox.append(c);
}
function syncChips() {
  allChip.classList.toggle('on', state.types.size === 0);
  for (const c of chipsBox.querySelectorAll('[data-key]')) c.classList.toggle('on', state.types.has(c.dataset.key));
}

for (const [v, label] of [[0, 'Any score'], [50, 'Score 50+'], [D.min_score, `Score ${D.min_score}+ (your threshold)`], [75, 'Score 75+']]
     .filter((x, i, a) => a.findIndex(y => y[0] === x[0]) === i).sort((a, b) => a[0] - b[0])) {
  $('min').append(el('option', { value: v, text: label }));
}
$('min').value = D.min_score;
$('min').onchange = e => { state.min = +e.target.value; render(); };
$('sort').onchange = e => { state.sort = e.target.value; render(); };
$('q').oninput = e => { state.q = e.target.value.toLowerCase().trim(); render(); };
$('onlyNew').onchange = e => { state.onlyNew = e.target.checked; render(); };
$('hideDone').onchange = e => { state.hideDone = e.target.checked; render(); };

function haystack(j) {
  return [j.title, j.company, j.location, j.summary, ...j.matching, ...j.missing, ...j.also.map(a => a.location)].join(' ').toLowerCase();
}
function card(j) {
  const cls = j.score >= 70 ? 's-good' : j.score >= 50 ? 's-mid' : 's-low';
  const title = el('div', { class: 'title' },
    j.posting_url ? el('a', { href: j.posting_url, target: '_blank', rel: 'noopener', text: j.title }) : j.title);
  if (j.new) title.append(el('span', { class: 'tag t-new', text: 'NEW' }));
  if (j.status) title.append(el('span', { class: 'tag t-st', text: STATUS[j.status] || j.status }));
  const where = [j.company, j.location, j.type_label, j.posted ? `posted ${j.posted}` : `found ${j.first_seen}`, `#${j.id}`]
    .filter(Boolean).join(' · ');
  const apply = j.apply_url
    ? el('a', { class: 'btn apply', href: j.apply_url, target: '_blank', rel: 'noopener', text: 'Apply ↗' })
    : el('span', { class: 'btn off', text: 'No link' });
  const cmd = `.venv\\Scripts\\python -m jobhunt prefill ${j.id}`;
  const copy = el('button', { class: 'btn ghost', text: 'Copy prefill', title: cmd });
  copy.onclick = async () => {
    try { await navigator.clipboard.writeText(cmd); copy.textContent = 'Copied!'; }
    catch { prompt('Copy this command:', cmd); }
    setTimeout(() => copy.textContent = 'Copy prefill', 1500);
  };
  const det = el('details', {}, el('summary', { text: 'Details' }));
  const kv = (k, v) => v && v.length ? el('div', { class: 'kv' }, el('b', { text: k }), Array.isArray(v) ? v.join(', ') : v) : null;
  for (const n of [kv('Verdict', j.verdict), kv('Matching', j.matching), kv('Gaps', j.missing), kv('Red flags', j.red_flags),
                   kv('Also posted in', j.also.map(a => `${a.location.split(',')[0]} (#${a.id})`))]) if (n) det.append(n);
  det.append(el('div', { class: 'kv' }, el('b', { text: 'Prefill' }), el('code', { text: cmd })));
  return el('div', { class: 'job' },
    el('div', { class: `score ${cls}`, text: String(j.score) }),
    title,
    el('div', { class: 'actions' }, apply, copy),
    el('div', { class: 'meta' }, where),
    el('div', { class: 'summary', text: j.summary }),
    det);
}
function render() {
  let rows = D.jobs.filter(j =>
    j.score >= state.min &&
    (state.types.size === 0 || state.types.has(j.type)) &&
    (!state.onlyNew || j.new) &&
    (!state.hideDone || !['submitted', 'skipped'].includes(j.status)) &&
    (!state.q || haystack(j).includes(state.q)));
  if (state.sort === 'new') rows = rows.slice().sort((a, b) => (b.first_seen + b.posted).localeCompare(a.first_seen + a.posted) || b.score - a.score);
  $('count').textContent = `Showing ${rows.length} of ${D.jobs.length}`;
  const list = $('list');
  list.replaceChildren(...(rows.length ? rows.map(card) : [el('div', { class: 'empty', text: 'No jobs match these filters.' })]));
}
render();
</script>
</body>
</html>
"""
