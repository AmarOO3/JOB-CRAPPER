"""
streamlit_dashboard.py — Local dashboard for the Job Application Agent.

Built entirely on database.py's own functions (get_matches, get_pipeline_summary,
get_run_history, set_status, update_job) — no raw SQL here, so this never
drifts from what agent.py and notifier.py actually read/write.

Run:
    /usr/bin/python3 -m pip install streamlit pandas --break-system-packages   # first time only
    /usr/bin/python3 -m streamlit run streamlit_dashboard.py
"""

import console_utf8  # noqa: F401  (UTF-8 safe printing on Windows)

import json
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from database import (
    get_matches,
    get_pipeline_summary,
    get_run_history,
    set_status,
    update_job,
)

CONFIG_PATH = Path("config.json")

STATUS_ORDER = [
    "new", "scored", "ats_filled", "tailored", "researched",
    "applied", "replied", "interviewing", "rejected", "ghosted",
]

st.set_page_config(page_title="Job Agent Dashboard", layout="wide")


# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------

def load_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def save_config(cfg: dict):
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

st.title("Job Application Agent")

tab_matches, tab_pipeline, tab_history, tab_settings = st.tabs(
    ["Today's Matches", "Pipeline Tracker", "Run History", "Settings"]
)

# --- Today's Matches ---------------------------------------------------
with tab_matches:
    cfg = load_config()
    default_min = cfg.get("job_search", {}).get("min_score", 60)
    min_score = st.slider("Minimum score", 0, 100, default_min, step=5)

    matches = get_matches(min_score=min_score)
    st.caption(f"{len(matches)} job(s) at or above {min_score}")

    for job in matches:
        with st.container(border=True):
            cols = st.columns([4, 1, 1, 1])
            cols[0].markdown(f"**{job['title']}** — {job['company']}")
            cols[0].caption(f"{job.get('location') or '—'} · {job.get('platform') or '—'}")
            cols[1].metric("Score", job["score"])
            cols[2].link_button("Apply", job["url"])

            if cols[3].button("Mark applied", key=f"apply_{job['id']}"):
                set_status(job["id"], "applied")
                update_job(job["id"], {"applied_date": date.today().isoformat()})
                st.rerun()

            with st.expander("Details"):
                st.write("**Why it matched:**", job.get("score_reasons") or "—")
                st.write("**Red flags:**", job.get("red_flags") or "—")
                if job.get("company_brief"):
                    st.write("**Company brief:**", job["company_brief"])
                if job.get("output_folder"):
                    st.code(job["output_folder"])
                note = st.text_area(
                    "Note", value=job.get("notes") or "", key=f"note_{job['id']}"
                )
                if note != (job.get("notes") or ""):
                    if st.button("Save note", key=f"savenote_{job['id']}"):
                        update_job(job["id"], {"notes": note})
                        st.rerun()

# --- Pipeline Tracker ---------------------------------------------------
with tab_pipeline:
    summary = get_pipeline_summary()
    ordered = {s: summary[s] for s in STATUS_ORDER if s in summary}
    for s, c in summary.items():  # keep any status not in the known ordering too
        if s not in ordered:
            ordered[s] = c

    if ordered:
        df = pd.DataFrame({"status": list(ordered.keys()), "count": list(ordered.values())})
        st.bar_chart(df.set_index("status"))
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("No jobs in the database yet — run agent.py first.")

# --- Run History ---------------------------------------------------
with tab_history:
    runs = get_run_history()
    if runs:
        df = pd.DataFrame(runs)
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("No runs logged yet.")

# --- Settings ---------------------------------------------------
with tab_settings:
    cfg = load_config()
    js = cfg.get("job_search", {})

    st.subheader("Job search")
    new_min_score = st.number_input("Minimum score", 0, 100, js.get("min_score", 60))
    new_max_apps = st.number_input(
        "Max applications per day", 1, 100, js.get("max_applications_per_day", 15)
    )
    new_locations = st.text_area("Locations (one per line)", "\n".join(js.get("locations", [])))
    new_keywords = st.text_area("Search keywords (one per line)", "\n".join(js.get("keywords", [])))
    new_avoid_companies = st.text_area(
        "Avoid companies (one per line)", "\n".join(js.get("avoid_companies", []))
    )
    new_avoid_keywords = st.text_area(
        "Avoid keywords (one per line)", "\n".join(js.get("avoid_keywords", []))
    )

    st.subheader("Notifications")
    notif = cfg.get("notifications", {})
    new_gmail = st.text_input("Gmail", notif.get("gmail", ""))
    st.caption("App password and API keys aren't shown here — edit those directly in config.json.")

    if st.button("Save settings"):
        cfg.setdefault("job_search", {})
        cfg["job_search"]["min_score"] = int(new_min_score)
        cfg["job_search"]["max_applications_per_day"] = int(new_max_apps)
        cfg["job_search"]["locations"] = [l.strip() for l in new_locations.splitlines() if l.strip()]
        cfg["job_search"]["keywords"] = [k.strip() for k in new_keywords.splitlines() if k.strip()]
        cfg["job_search"]["avoid_companies"] = [
            c.strip() for c in new_avoid_companies.splitlines() if c.strip()
        ]
        cfg["job_search"]["avoid_keywords"] = [
            k.strip() for k in new_avoid_keywords.splitlines() if k.strip()
        ]
        cfg.setdefault("notifications", {})
        cfg["notifications"]["gmail"] = new_gmail
        save_config(cfg)
        st.success("Saved to config.json")