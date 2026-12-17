"""
database.py — SQLite schema and helper functions
Every stage reads and writes through here. Single source of truth.

Status pipeline:
new → scored → ats_filled → tailored → researched → applied → replied → interviewing → rejected → ghosted

(ats_filled and researched are set directly by ats_filler.py and research.py —
status is a free-text column, so nothing enforces this list at the DB level,
but this is the pipeline the rest of the codebase assumes.)
"""

import console_utf8  # noqa: F401  (UTF-8 safe printing on Windows)

import json
import os
import sqlite3
from datetime import datetime
from typing import Optional

from dotenv import load_dotenv

load_dotenv()
DB_PATH = os.getenv("DB_PATH", "jobs.db")

# Jobs a human should actually see today — the definition notifier.py and the
# dashboard both need. Kept here once so nothing drifts out of sync.
MATCH_STATUSES = ("tailored", "researched", "ats_filled")


def get_connection():
    """Get a database connection. Creates DB if it doesn't exist."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # rows behave like dicts
    return conn


def init_db():
    """
    Create all tables if they don't exist.
    Safe to run multiple times — won't overwrite existing data.
    """
    conn = get_connection()
    cursor = conn.cursor()

    # ── Main jobs table ────────────────────────────────────────
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            url             TEXT UNIQUE NOT NULL,
            platform        TEXT NOT NULL,        -- wellfound / linkedin / naukri / indeed
            title           TEXT NOT NULL,
            company         TEXT NOT NULL,
            location        TEXT,
            salary          TEXT,
            job_type        TEXT,                 -- full-time / contract / remote
            jd_text         TEXT,                 -- full job description
            posted_date     TEXT,

            -- Scoring (set by scorer.py)
            score           INTEGER DEFAULT NULL,
            score_reasons   TEXT DEFAULT NULL,    -- JSON array of strings
            red_flags       TEXT DEFAULT NULL,    -- JSON array of strings

            -- Tailoring (set by ats_filler.py + resume_tailor.py)
            tailored_bullets TEXT DEFAULT NULL,   -- JSON — updated resume bullets
            cover_letter    TEXT DEFAULT NULL,
            output_folder   TEXT DEFAULT NULL,    -- path to outputs/company_role/

            -- Research (set by research.py)
            company_brief   TEXT DEFAULT NULL,

            -- Tracking
            status          TEXT DEFAULT 'new',   -- the pipeline status
            applied_date    TEXT DEFAULT NULL,
            notes           TEXT DEFAULT NULL,    -- your personal notes

            -- Timestamps
            scraped_at      TEXT DEFAULT (datetime('now')),
            updated_at      TEXT DEFAULT (datetime('now'))
        )
    """)

    # ── Index on status for fast filtering ────────────────────
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_status ON jobs(status)
    """)

    # ── Index on URL for fast deduplication ───────────────────
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_url ON jobs(url)
    """)

    # ── Index on score — get_matches() filters/sorts by this every call ────
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_score ON jobs(score)
    """)

    # ── Run log — tracks each agent run ───────────────────────
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS run_log (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at          TEXT DEFAULT (datetime('now')),
            scraped_count   INTEGER DEFAULT 0,
            scored_count    INTEGER DEFAULT 0,
            matched_count   INTEGER DEFAULT 0,   -- score >= threshold
            tailored_count  INTEGER DEFAULT 0,
            errors          TEXT DEFAULT NULL     -- JSON array of error messages
        )
    """)

    conn.commit()
    conn.close()
    print("✅ Database ready —", DB_PATH)


# ── Helper functions used by every stage ──────────────────────

def job_exists(url: str) -> bool:
    """Check if a job URL is already in the database."""
    conn = get_connection()
    result = conn.execute("SELECT 1 FROM jobs WHERE url = ?", (url,)).fetchone()
    conn.close()
    return result is not None


def insert_job(job: dict) -> int:
    """Insert a new job. Returns the new row ID."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR IGNORE INTO jobs
            (url, platform, title, company, location, salary, job_type, jd_text, posted_date)
        VALUES
            (:url, :platform, :title, :company, :location, :salary, :job_type, :jd_text, :posted_date)
    """, job)
    conn.commit()
    row_id = cursor.lastrowid
    conn.close()
    return row_id


def get_job(job_id: int) -> Optional[dict]:
    """Get a single job by id. Used by anything working with one row at a
    time (tracker.py note/status commands, dashboard detail views) instead
    of each caller writing its own SELECT."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_jobs_by_status(status: str) -> list:
    """Get all jobs with a given status. Used by each pipeline stage."""
    conn = get_connection()
    jobs = conn.execute(
        "SELECT * FROM jobs WHERE status = ? ORDER BY scraped_at DESC",
        (status,)
    ).fetchall()
    conn.close()
    return [dict(j) for j in jobs]


def get_matches(statuses: tuple = MATCH_STATUSES, min_score: int = 0) -> list:
    """
    Jobs a human should see: any of `statuses`, scored at or above
    `min_score`, best score first.

    This is the one place that logic lives — notifier.py's daily email and
    the dashboard's "Today's Matches" tab should both call this instead of
    each writing their own status-IN(...) query, so the definition of
    "worth showing" never drifts between the two.
    """
    placeholders = ",".join("?" for _ in statuses)
    conn = get_connection()
    rows = conn.execute(
        f"""SELECT * FROM jobs
            WHERE status IN ({placeholders}) AND score >= ?
            ORDER BY score DESC""",
        (*statuses, min_score),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_job(job_id: int, fields: dict):
    """
    Update any fields on a job row.
    Always updates updated_at timestamp automatically.
    """
    fields = dict(fields)  # don't mutate the caller's dict
    fields["updated_at"] = datetime.now().isoformat()
    fields["id"] = job_id

    set_clause = ", ".join([f"{k} = :{k}" for k in fields if k != "id"])
    conn = get_connection()
    conn.execute(f"UPDATE jobs SET {set_clause} WHERE id = :id", fields)
    conn.commit()
    conn.close()


def set_status(job_id: int, status: str):
    """Shortcut to update just the status of a job."""
    update_job(job_id, {"status": status})


def get_pipeline_summary() -> dict:
    """Returns count of jobs at each status — for the dashboard and notifications."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT status, COUNT(*) as count
        FROM jobs
        GROUP BY status
        ORDER BY count DESC
    """).fetchall()
    conn.close()
    return {row["status"]: row["count"] for row in rows}


def log_run(scraped: int, scored: int, matched: int, tailored: int, errors: list = None):
    """Log the results of an agent run."""
    conn = get_connection()
    conn.execute("""
        INSERT INTO run_log (scraped_count, scored_count, matched_count, tailored_count, errors)
        VALUES (?, ?, ?, ?, ?)
    """, (scraped, scored, matched, tailored, json.dumps(errors or [])))
    conn.commit()
    conn.close()


def get_run_history(limit: int = 20) -> list:
    """Most recent agent runs, newest first. Used by the dashboard's Run
    History tab — there was no getter for run_log before this."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM run_log ORDER BY run_at DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


if __name__ == "__main__":
    init_db()
    print("Pipeline summary:", get_pipeline_summary())