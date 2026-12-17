"""
agent.py — Master runner. Orchestrates the full pipeline.
Run this every morning: /usr/bin/python3 agent.py

Pipeline:
1. init_db       — ensure database exists
2. scraper       — scrape new jobs from all platforms
3. scorer        — score all new jobs with Gemini
4. ats_filler    — keyword gap fill for 70+ jobs
5. resume_tailor — generate tailored .docx + cover letter
6. research      — company snapshot with ReAct loop
7. notifier      — send email summary
8. log_run       — save run stats to database
"""

import console_utf8  # noqa: F401  (UTF-8 safe printing on Windows)

import asyncio
import traceback
import warnings
import json
warnings.filterwarnings("ignore")

from datetime import datetime
from database import init_db, get_pipeline_summary, log_run


def load_config() -> dict:
    try:
        with open("config.json", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


async def run_pipeline():
    print("\n" + "="*50)
    print(f"JOB AGENT — {datetime.now().strftime('%d %b %Y, %I:%M %p')}")
    print("="*50)

    stats = {
        "scraped": 0,
        "scored": 0,
        "matched": 0,
        "tailored": 0,
        "errors": []
    }

    # ── Stage 1: Database ──────────────────────────────────────
    print("\n[1/7] Setting up database...")
    try:
        init_db()
    except Exception as e:
        print(f"DB init failed: {e}")
        return

    # ── Stage 2: Scrape ───────────────────────────────────────
    print("\n[2/7] Scraping job listings...")
    try:
        from scraper import run_scraper
        stats["scraped"] = await run_scraper()
    except Exception as e:
        msg = f"Scraper error: {e}"
        print(f"  {msg}")
        stats["errors"].append(msg)
        traceback.print_exc()

    # ── Stage 3: Score ────────────────────────────────────────
    print("\n[3/7] Scoring jobs with Gemini...")
    try:
        from scorer import run_scorer
        result = run_scorer()   # NOT async — no await
        stats["scored"]  = result["scored"]
        stats["matched"] = result["matched"]
    except Exception as e:
        msg = f"Scorer error: {e}"
        print(f"  {msg}")
        stats["errors"].append(msg)
        traceback.print_exc()

    # ── Stage 4: ATS keyword fill ─────────────────────────────
    print("\n[4/7] ATS keyword gap filling...")
    try:
        from ats_filler import run_ats_filler
        stats["tailored"] = await run_ats_filler()
    except Exception as e:
        msg = f"ATS filler error: {e}"
        print(f"  {msg}")
        stats["errors"].append(msg)
        traceback.print_exc()

    # ── Stage 5: Resume tailoring ─────────────────────────────
    print("\n[5/7] Generating tailored resumes + cover letters...")
    try:
        from resume_tailor import run_resume_tailor
        await run_resume_tailor()
    except Exception as e:
        msg = f"Resume tailor error: {e}"
        print(f"  {msg}")
        stats["errors"].append(msg)
        traceback.print_exc()

    # ── Stage 6: Company research ─────────────────────────────
    print("\n[6/7] Researching companies...")
    try:
        from research import run_research
        run_research()   # NOT async
    except Exception as e:
        msg = f"Research error: {e}"
        print(f"  {msg}")
        stats["errors"].append(msg)
        traceback.print_exc()

    # ── Stage 7: Notify ───────────────────────────────────────
    print("\n[7/7] Sending email summary...")
    try:
        from notifier import send_daily_summary
        send_daily_summary(stats)
    except Exception as e:
        msg = f"Notifier error: {e}"
        print(f"  {msg}")
        stats["errors"].append(msg)

    # ── Log run ───────────────────────────────────────────────
    log_run(
        scraped=stats["scraped"],
        scored=stats["scored"],
        matched=stats["matched"],
        tailored=stats["tailored"],
        errors=stats["errors"]
    )

    # ── Final summary ─────────────────────────────────────────
    print("\n" + "="*50)
    print("RUN COMPLETE")
    print(f"  Scraped : {stats['scraped']} new jobs")
    print(f"  Scored  : {stats['scored']} jobs")
    print(f"  Matched : {stats['matched']} jobs (>=70)")
    print(f"  Tailored: {stats['tailored']} packages")
    print(f"  Errors  : {len(stats['errors'])}")

    if stats["errors"]:
        print("\nErrors:")
        for err in stats["errors"]:
            print(f"  - {err}")

    print("\nPipeline status:")
    for status, count in get_pipeline_summary().items():
        print(f"  {status:<15} {count} jobs")

    print("="*50 + "\n")


if __name__ == "__main__":
    asyncio.run(run_pipeline())