# Job Hunt Agent

An AI agent that runs every morning, **finds new jobs** across German job boards and company career sites,
**scores each one against your resume** with an LLM, and keeps one page of ranked matches with Apply links.
When you pick a job, a second agent **prefills the application form** in a real browser. You review it and
click Submit yourself.

It targets the German market for students and graduates: **Master's/Bachelor's theses, internships
(Praktikum), working-student roles and graduate trainee programs**. It reads German and English postings.

![All scored jobs, with filters and Apply links](docs/jobs-page.png)

*The jobs page, shown with sample data.*

## What it does

| Step | How |
|---|---|
| **Discover** | Pulls postings from the Bundesagentur für Arbeit job board (Germany's largest) and from company boards on SmartRecruiters, Greenhouse, Lever, Ashby and Personio, plus any careers page (via Playwright). About 3,000 postings per run. |
| **Store & dedupe** | Upserts into PostgreSQL, tracks first/last seen, and closes postings that disappear. The same ad posted in several cities is scored once. |
| **Classify** | Tags each role from its title and ATS metadata, in German and English: thesis, internship, working student, graduate trainee, PhD, entry level. |
| **Pre-filter** | Free, rule-based filters (role type, Germany, keywords, age) run before any LLM call. Full descriptions are fetched only for the jobs that pass. |
| **Score** | An OpenAI Agents SDK agent returns a structured `JobScore` (0–100, verdict, matching skills, gaps, red flags). It checks eligibility for student roles: German level, enrollment, start date, degree level, work permit. |
| **Report** | Rebuilds `reports/jobs.html` (filterable, searchable, Apply buttons) and `jobs.csv` after every run, plus a daily Markdown digest. |
| **Prefill** | A second agent fills the application form through a small set of Playwright tools. It has **no submit tool**, so a person always submits. |
| **Schedule** | A Windows scheduled task runs it daily. It waits for Docker/Postgres, runs on battery, and catches up after sleep. |

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        BA[Bundesagentur für Arbeit API]
        ATS[SmartRecruiters · Greenhouse · Lever · Ashby · Personio]
        CP[Any careers page - Playwright]
    end
    Sources --> U[Upsert + dedupe<br/>PostgreSQL]
    U --> C[Role-type classifier<br/>DE + EN rules]
    C --> F[Pre-filter<br/>type · country · keywords · age]
    F --> D[Fetch full descriptions<br/>only for survivors]
    D --> S[Scorer agent<br/>OpenAI Agents SDK<br/>structured output]
    S --> R[jobs.html · jobs.csv · daily digest]
    R -->|you pick a job| P[Prefill agent<br/>Playwright tools, no submit]
    P -->|you review and submit| Done((Applied))
```

## Tech stack

- **Python 3.10+**, Typer CLI, Pydantic, Rich
- **OpenAI Agents SDK**: two agents, one with structured output for scoring and one with tools for form filling.
  Works with OpenAI or any OpenAI-compatible API (Google Gemini free tier, Ollama, Groq, ...).
- **Playwright**: drives the application forms (text, selects, radios, checkboxes, comboboxes, file uploads)
  and scrapes careers pages.
- **PostgreSQL 16** (Docker) with **SQLAlchemy 2.0**: jobs, scores, applications, run history.
- **httpx** (async) for job-board APIs, **pypdf** for resume parsing.
- **pytest**: 50 offline tests, including Playwright tests against a local HTML form and a stub LLM server.

## Design decisions

- **A person stays in control.** The prefill agent can only list fields, fill text, pick options, tick
  boxes and upload documents. Anything it can't answer from your profile (salary, attestations) is listed for
  you, and free-text answers it drafts are flagged for review.
- **Untrusted input.** Job ads and web pages are treated as data. The agents are told to ignore instructions
  inside them, and the HTML report escapes all ad text.
- **Cost control.** Cheap rule-based filters cut ~3,000 postings to a few hundred before any LLM call.
  Duplicate ads are scored once, scores are cached per resume version (a resume hash), and a per-run cap
  limits spending.
- **Free-tier friendly.** A client-side rate limiter keeps requests under the provider's requests-per-minute
  limit. HTTP 429s are retried after the delay the provider asks for. A used-up daily quota stops the run
  cleanly, and the remaining jobs are scored on the next run.
- **Robust runs.** Each score is committed as soon as it's done, so an interrupted run keeps its progress.
  A Postgres advisory lock prevents two scoring runs from overlapping. Bad keys or unknown models fail fast
  with the provider's own error message.

## Quick start (Windows / PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m playwright install chromium
docker compose up -d                                   # PostgreSQL on localhost:5432
copy .env.example .env                                 # add an API key (OpenAI or Gemini free tier)
copy config\profile.example.yaml config\profile.yaml   # your details, used for scoring and prefill
# put your resume at data\resume.pdf (text-based PDF)
.venv\Scripts\python -m jobhunt init-db
.venv\Scripts\python -m jobhunt run-daily              # discover + score + build reports\jobs.html
.venv\Scripts\python -m jobhunt report                 # open the jobs page
```

Run it every morning at 08:00:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_daily_task.ps1 -Time 08:00
```

On macOS or Linux the same commands work with `.venv/bin/python`; schedule `python -m jobhunt run-daily` with cron.

## Commands

```text
jobhunt run-daily                  discover, score, write the digest and jobs.html
jobhunt discover / score           run one stage on its own
jobhunt list [-t thesis -t ...]    best open matches in the terminal
jobhunt report                     rebuild and open reports/jobs.html
jobhunt prefill 42 | --top 5       fill application forms in a browser; you submit
jobhunt mark 42 submitted          record an application status
jobhunt types                      open jobs per role type
```

## Configuration

- `config/search.yaml`: role types, countries, keywords, title exclusions, `min_score`, `max_scores_per_run`,
  and the job sources to watch (Arbeitsagentur search terms, company boards).
- `config/profile.yaml`: contact details, studies, languages, availability and documents. Used to judge
  eligibility and to fill forms. It's gitignored.
- `.env`: LLM provider, model, rate limit, database URL. See `.env.example`. It's gitignored.

## Project structure

```text
jobhunt/
  sources/        job-board clients (Arbeitsagentur, SmartRecruiters, Greenhouse, Lever, Ashby, Personio, careers pages)
  llm/            scorer agent, prefill agent + tools, provider setup, rate limiter
  prefill/        Playwright form scanner and filler
  classify.py     role-type tagging (German + English)
  discovery.py    upsert, dedupe, pre-filter
  pipeline.py     daily run: discover -> filter -> score -> report
  report.py       jobs.html / jobs.csv
  db.py           SQLAlchemy models
  cli.py          Typer CLI
scripts/          scheduled task setup and the morning run script
tests/            50 offline tests
```

## Tests

```powershell
.venv\Scripts\python -m pytest
```

All tests run offline. The form tests drive a local HTML form with Playwright, and the provider test uses a
stub OpenAI-compatible server.

## License

MIT
