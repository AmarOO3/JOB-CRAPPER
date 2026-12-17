# Job Application Agent

Reads four job boards every morning, scores each role against a structured profile,
writes a tailored resume and cover letter for the ones worth applying to, researches
the company, and emails the shortlist. You review and apply.

Co-built with [Arnav Bajaj](https://github.com/arnav272).

## Pipeline

`agent.py` runs seven stages. Each is wrapped so one failure is logged and the run
continues rather than dying.

| # | Stage | Module | What it does |
|---|-------|--------|--------------|
| 1 | Database | `database.py` | SQLite, 22-column `jobs` table plus a `run_log` |
| 2 | Scrape | `scraper.py` | Four sources; de-duplicates by URL, applies the avoid lists |
| 3 | Score | `scorer.py` | LLM scores each new job 0–100 against the profile |
| 4 | ATS fill | `ats_filler.py` | Keyword gap between the job description and the profile |
| 5 | Tailor | `resume_tailor.py` | Tailored `.docx` resume and a cover letter per match |
| 6 | Research | `research.py` | ReAct loop over web search, summarised into a company brief |
| 7 | Notify | `notifier.py` | Emails the shortlist; optional WhatsApp line |

Jobs move through `new → scored → ats_filled → tailored → researched → applied →
replied → interviewing → rejected / ghosted`.

## Sources

| Source | How | Notes |
|--------|-----|-------|
| LinkedIn | Playwright, headless Chromium | Last 24 hours. No login, so it can be throttled |
| Internshala | Playwright | Keyword slug search |
| Remotive | Public JSON API | Remote roles |
| Arbeitnow | Public JSON API | Remote and Europe |

## Scoring

Groq. The model is set in `config.json` (`groq_model`) and falls back through a list
if that one is not served by your key. Returns structured JSON per job: `score`,
`reasons`, `red_flags`, `seniority_fit`, `stack_overlap`, `apply_recommendation`.

The prompt is built from `resume.json` and the `candidate_experience` line in config,
so the same job scores differently for different people.

## Research

A small ReAct loop rather than a single search: the model decides what to look for,
searches DuckDuckGo, reads the snippets, decides whether it knows enough, and searches
again from a different angle if not. Gemini 2.5 Flash writes the brief. If Gemini's
free quota runs out, research stops for the day and the other six stages still run.

## Output

One folder per match under `outputs/<company_role>/`:

- `resume_tailored.docx` — bullets rewritten against that job's keywords
- `application_package.txt` — apply link, score reasons, company brief, cover letter
- `company_brief.txt`

## Setup

**Windows**

```powershell
powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1
```

**macOS / Linux**

```bash
bash setup.sh
```

Then fill in `config.json` — profile, search keywords, and three free credentials:

| Service | Where |
|---------|-------|
| Groq | console.groq.com/keys |
| Gemini | aistudio.google.com/apikey |
| Gmail app password | myaccount.google.com/apppasswords (needs 2-Step Verification on first) |

Fill in `resume.json` too. **Every resume and cover letter is built from that file**,
so write only things that are true and use real numbers or none.

## Run

```bash
python preflight.py   # checks keys, models, SMTP, Chromium, database — do this first
python agent.py       # the full run
python tracker.py top 10
python -m streamlit run streamlit_dashboard.py
```

`preflight.py` verifies that your key actually serves one of the candidate models,
that the Gmail app password signs in to SMTP, and that Chromium launches, before a
run spends any quota.

## Known limits

- LinkedIn is scraped without a login and can return zero results on a bad day. The
  other three sources carry the run.
- Free tiers bound it: Groq roughly 1,000 requests a day, Gemini's free quota covers
  research only.
- Everything written is AI-written. Read it before you send it.
- A morning digest needs something awake in the morning. On a laptop that means the
  laptop is on; a hosted cron is the better home.

## Private files

`config.json`, `.env`, `resume.json`, `jobs.db` and `outputs/` are gitignored. Keep
them that way — the first two hold your keys and the third is your CV.
