"""
tracker.py — CLI pipeline tracker
Update job status manually from terminal after you apply.

Usage:
  python tracker.py list                    # show all jobs by status
  python tracker.py applied <job_id>        # mark job as applied
  python tracker.py replied <job_id>        # got a reply
  python tracker.py interviewing <job_id>   # interview booked
  python tracker.py rejected <job_id>       # rejected
  python tracker.py ghosted <job_id>        # no reply after 10 days
  python tracker.py note <job_id> "text"    # add a note to a job
  python tracker.py stats                   # show pipeline stats
"""

import console_utf8  # noqa: F401  (UTF-8 safe printing on Windows)

import sys
import json
import warnings
warnings.filterwarnings("ignore")

from database import (
    get_connection, get_pipeline_summary,
    update_job, set_status, init_db
)

VALID_STATUSES = [
    "new", "scored", "ats_filled", "tailored",
    "researched", "applied", "replied",
    "interviewing", "rejected", "ghosted"
]

STATUS_EMOJI = {
    "new":          "🆕",
    "scored":       "🧠",
    "ats_filled":   "✏️",
    "tailored":     "📝",
    "researched":   "🔍",
    "applied":      "📤",
    "replied":      "💬",
    "interviewing": "🎯",
    "rejected":     "❌",
    "ghosted":      "👻"
}


def list_jobs(status_filter: str = None):
    """List all jobs, optionally filtered by status."""
    conn = get_connection()

    if status_filter:
        jobs = conn.execute(
            "SELECT * FROM jobs WHERE status = ? ORDER BY score DESC",
            (status_filter,)
        ).fetchall()
        print(f"\n{'='*60}")
        print(f"Jobs with status: {status_filter.upper()}")
    else:
        jobs = conn.execute(
            "SELECT * FROM jobs ORDER BY score DESC, scraped_at DESC"
        ).fetchall()
        print(f"\n{'='*60}")
        print(f"ALL JOBS IN PIPELINE")

    print(f"{'='*60}")

    if not jobs:
        print("  No jobs found.")
        conn.close()
        return

    for job in jobs:
        job = dict(job)
        emoji = STATUS_EMOJI.get(job["status"], "•")
        score = f"{job['score']}/100" if job.get("score") else "unscored"
        print(
            f"\n  ID: {job['id']}  {emoji} {job['status'].upper()}\n"
            f"  {job['title']} @ {job['company']}\n"
            f"  Score: {score}  |  Platform: {job['platform']}  |  {job['location']}\n"
            f"  URL: {job['url'][:60]}..."
        )
        if job.get("notes"):
            print(f"  Note: {job['notes']}")

    print(f"\n{'='*60}")
    print(f"Total: {len(jobs)} jobs")
    conn.close()


def show_stats():
    """Show pipeline funnel stats."""
    summary = get_pipeline_summary()
    total = sum(summary.values())

    print(f"\n{'='*40}")
    print(f"PIPELINE STATS")
    print(f"{'='*40}")

    for status in VALID_STATUSES:
        count = summary.get(status, 0)
        if count > 0:
            bar = "█" * min(count, 20)
            emoji = STATUS_EMOJI.get(status, "•")
            print(f"  {emoji} {status:<15} {count:>3}  {bar}")

    print(f"{'─'*40}")
    print(f"  Total jobs tracked: {total}")

    # Response rate
    applied      = summary.get("applied", 0)
    replied      = summary.get("replied", 0)
    interviewing = summary.get("interviewing", 0)

    if applied > 0:
        response_rate = ((replied + interviewing) / applied) * 100
        interview_rate = (interviewing / applied) * 100
        print(f"\n  Response rate   : {response_rate:.0f}%")
        print(f"  Interview rate  : {interview_rate:.0f}%")

    print(f"{'='*40}\n")


def show_top_matches(limit: int = 10):
    """Show top scoring unreviewed matches."""
    conn = get_connection()
    jobs = conn.execute(
        """SELECT * FROM jobs
           WHERE status = 'researched' AND score >= 70
           ORDER BY score DESC LIMIT ?""",
        (limit,)
    ).fetchall()
    conn.close()

    print(f"\n{'='*60}")
    print(f"TOP {limit} MATCHES — Ready to apply")
    print(f"{'='*60}")

    if not jobs:
        print("  No researched matches ready. Run agent.py first.")
        return

    for job in jobs:
        job = dict(job)
        reasons = json.loads(job.get("score_reasons", "[]"))
        print(
            f"\n  [{job['id']}] {job['score']}/100 — {job['title']} @ {job['company']}\n"
            f"  {job['platform']} | {job['location']}\n"
            f"  ✓ {reasons[0] if reasons else 'Good match'}\n"
            f"  Folder: {job.get('output_folder', 'N/A')}\n"
            f"  Apply:  {job['url']}"
        )


def main():
    init_db()

    if len(sys.argv) < 2:
        print(__doc__)
        return

    cmd = sys.argv[1].lower()

    if cmd == "list":
        filter_status = sys.argv[2] if len(sys.argv) > 2 else None
        list_jobs(filter_status)

    elif cmd == "stats":
        show_stats()

    elif cmd == "top":
        limit = int(sys.argv[2]) if len(sys.argv) > 2 else 10
        show_top_matches(limit)

    elif cmd in VALID_STATUSES and len(sys.argv) > 2:
        job_id = int(sys.argv[2])
        set_status(job_id, cmd)
        print(f"✅ Job {job_id} marked as: {cmd}")

    elif cmd == "note" and len(sys.argv) > 3:
        job_id = int(sys.argv[2])
        note = sys.argv[3]
        update_job(job_id, {"notes": note})
        print(f"✅ Note added to job {job_id}: {note}")

    elif cmd == "applied" and len(sys.argv) > 2:
        job_id = int(sys.argv[2])
        from datetime import datetime
        update_job(job_id, {
            "status": "applied",
            "applied_date": datetime.now().strftime("%Y-%m-%d")
        })
        print(f"✅ Job {job_id} marked as applied")

    else:
        print("Unknown command. Run: python tracker.py")
        print(__doc__)


if __name__ == "__main__":
    main()