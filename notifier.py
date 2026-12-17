"""
notifier.py — Email summary + WhatsApp
Shows tailored + researched jobs with URLs in email
"""

import os
import json
import smtplib
import warnings
warnings.filterwarnings("ignore")

import requests
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from database import get_pipeline_summary, get_connection, init_db
from dotenv import load_dotenv

load_dotenv()


def load_config() -> dict:
    try:
        with open("config.json", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def get_creds():
    config = load_config()
    notif = config.get("notifications", {})
    return {
        "wa_phone":  notif.get("whatsapp_phone")  or os.getenv("CALLMEBOT_PHONE", ""),
        "wa_key":    notif.get("whatsapp_apikey") or os.getenv("CALLMEBOT_API_KEY", ""),
        "email":     notif.get("gmail")            or os.getenv("YOUR_EMAIL", ""),
        "app_pass":  notif.get("gmail_app_password") or os.getenv("EMAIL_APP_PASSWORD", ""),
        "threshold": int(load_config().get("job_search", {}).get("min_score", 60))
    }


def send_whatsapp(message: str) -> bool:
    creds = get_creds()
    if not creds["wa_phone"] or not creds["wa_key"]:
        print("  WhatsApp not configured — skipping")
        return False
    try:
        r = requests.get(
            "https://api.callmebot.com/whatsapp.php",
            params={"phone": creds["wa_phone"], "text": message, "apikey": creds["wa_key"]},
            timeout=10
        )
        if r.status_code == 200:
            print("  WhatsApp sent")
            return True
        print(f"  WhatsApp failed: {r.status_code}")
        return False
    except Exception as e:
        print(f"  WhatsApp error: {e}")
        return False


def send_email(subject: str, body: str) -> bool:
    creds = get_creds()
    if not creds["email"] or not creds["app_pass"] or "xxxx" in creds["app_pass"]:
        print("  Email not configured — skipping")
        return False
    try:
        msg = MIMEMultipart()
        msg["Subject"] = subject
        msg["From"]    = creds["email"]
        msg["To"]      = creds["email"]
        msg.attach(MIMEText(body, "plain"))
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(creds["email"], creds["app_pass"])
            server.sendmail(creds["email"], creds["email"], msg.as_string())
        print("  Email sent")
        return True
    except Exception as e:
        print(f"  Email error: {e}")
        return False


def get_top_matches(limit: int = 5) -> list:
    """Get top matches from tailored + researched jobs — includes URL."""
    creds = get_creds()
    threshold = creds["threshold"]
    conn = get_connection()
    jobs = conn.execute(
        """SELECT * FROM jobs
           WHERE status IN ('tailored', 'researched', 'ats_filled')
           AND score >= ?
           ORDER BY score DESC
           LIMIT ?""",
        (threshold, limit)
    ).fetchall()
    conn.close()
    return [dict(j) for j in jobs]


def send_daily_summary(stats: dict):
    print("\n  Sending daily summary...")
    creds = get_creds()

    scraped  = stats.get("scraped", 0)
    scored   = stats.get("scored", 0)
    matched  = stats.get("matched", 0)
    tailored = stats.get("tailored", 0)
    errors   = stats.get("errors", [])

    top_matches = get_top_matches()
    pipeline    = get_pipeline_summary()

    # ── WhatsApp — short ──────────────────────────────────────
    wa_lines = [
        "Job Agent Summary",
        f"Scraped : {scraped} | Scored: {scored} | Matched: {matched}",
    ]
    if top_matches:
        wa_lines.append("Top matches:")
        for j in top_matches[:3]:
            wa_lines.append(f"  {j['score']}/100 — {j['title']} @ {j['company']}")
        wa_lines.append("Check Gmail for full details + links")
    else:
        wa_lines.append("No strong matches today")

    send_whatsapp("\n".join(wa_lines))

    # ── Email — full details with URLs ────────────────────────
    lines = [
        "JOB AGENT — DAILY SUMMARY",
        "=" * 50,
        f"Scraped  : {scraped} new jobs",
        f"Scored   : {scored} jobs",
        f"Matched  : {matched} jobs (score >= {creds['threshold']})",
        f"Packages : {tailored} application packages ready",
        f"Errors   : {len(errors)}",
        "",
        "TOP MATCHES — READY TO APPLY",
        "-" * 50,
    ]

    if top_matches:
        for job in top_matches:
            reasons = json.loads(job.get("score_reasons", "[]"))
            lines += [
                "",
                f"  {job['score']}/100 — {job['title']} @ {job['company']}",
                f"  Platform : {job['platform']}",
                f"  Location : {job['location']}",
                f"  Apply    : {job['url']}",
                f"  Why      : {reasons[0] if reasons else 'Good match'}",
                f"  Folder   : {job.get('output_folder', 'outputs/' + job['company'][:20])}",
            ]
            if job.get("company_brief"):
                lines.append(f"  Company  : {job['company_brief'][:150]}...")
    else:
        lines.append("  No strong matches today — check outputs/ folder for any packages")

    lines += [
        "",
        "PIPELINE STATUS",
        "-" * 50,
    ]
    for status, count in pipeline.items():
        lines.append(f"  {status:<15} {count} jobs")

    lines += [
        "",
        "ACTION: Open the Apply links above, use the resume in the Folder path",
        "=" * 50,
    ]

    send_email(
        subject=f"Job Agent: {matched} matches today | {scraped} scraped",
        body="\n".join(lines)
    )


def test_notifications():
    print("Testing WhatsApp...")
    send_whatsapp("Job Agent test — working!")
    print("Testing Email...")
    send_email(
        "Job Agent test — Email working",
        "Your job agent notifications are configured correctly."
    )


if __name__ == "__main__":
    init_db()
    test_notifications()