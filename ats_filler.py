"""
ats_filler.py — ATS keyword gap filler using Groq (LLaMA 3.1 70B)
Groq handles the high-volume structured task
Gemini saved for creative tasks only

Status: scored → ats_filled
"""

import asyncio
import json
import os
import re
import time
import warnings
warnings.filterwarnings("ignore")

from groq import Groq
from database import get_jobs_by_status, update_job, init_db
from dotenv import load_dotenv

load_dotenv()


def load_config() -> dict:
    try:
        with open("config.json", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def load_resume() -> dict:
    with open("resume.json", encoding="utf-8") as f:
        return json.load(f)


def get_groq_key() -> str:
    config = load_config()
    return config.get("groq_api_key") or os.getenv("GROQ_API_KEY", "")


def get_threshold() -> int:
    config = load_config()
    return config.get("job_search", {}).get("min_score", 70)


def clean_json(text: str) -> str:
    text = text.strip()
    text = re.sub(r'^```json\s*', '', text)
    text = re.sub(r'^```\s*', '', text)
    text = re.sub(r'\s*```$', '', text)
    return text.strip()


def _groq_model() -> str:
    """Single source of truth for the Groq model (see scorer.working_model)."""
    from scorer import working_model
    return working_model()


def fill_ats_keywords(client: Groq, job: dict, resume: dict) -> dict:
    bullets_text = ""
    for project in resume.get("projects", []):
        bullets_text += f"\n{project['name']}:\n"
        for b in project.get("bullets", []):
            bullets_text += f"  - {b}\n"
    for exp in resume.get("experience", []):
        bullets_text += f"\n{exp['company']} ({exp['role']}):\n"
        for b in exp.get("bullets", []):
            bullets_text += f"  - {b}\n"

    skills_flat = (
        resume["skills"].get("ai_ml", []) +
        resume["skills"].get("frontend", []) +
        resume["skills"].get("automation", []) +
        resume["skills"].get("backend", [])
    )

    prompt = f"""You are an ATS optimization expert.

STRICT RULES:
1. ONLY add keywords the candidate genuinely has experience with
2. NEVER invent skills or experiences
3. Reword bullets to use JD's exact phrasing where honest
4. Keep bullets concise — action verb first
5. If a keyword has NO match in experience — leave it out

CANDIDATE SKILLS: {', '.join(skills_flat)}

CURRENT BULLETS:
{bullets_text}

JOB: {job['title']} at {job['company']}
JD: {job['jd_text'][:1500] if job['jd_text'] else 'Not available'}

Return ONLY valid JSON:
{{
  "missing_keywords": ["keyword1", "keyword2"],
  "keywords_added": ["keyword1"],
  "updated_bullets": {{
    "Project One": ["updated bullet 1", "updated bullet 2"],
    "Project Two": ["updated bullet 1"],
    "Project Three": ["updated bullet 1"],
    "Company Name": ["updated bullet 1"]
  }}
}}
Only include projects that needed updating."""

    # Same JSON hardening as the scorer: ask for JSON mode, leave room for a
    # reasoning model's preamble, and retry once before giving up.
    from scorer import _ask_for_json
    return _ask_for_json(client, _groq_model(), prompt)


async def run_ats_filler() -> int:
    threshold = get_threshold()
    scored_jobs = get_jobs_by_status("scored")
    matched = [j for j in scored_jobs if (j.get("score") or 0) >= threshold]

    if not matched:
        print("  No matched jobs to ATS-fill.")
        return 0

    print(f"\n  ATS filling {len(matched)} matched jobs with Groq...")
    client = Groq(api_key=get_groq_key())
    resume = load_resume()
    processed = 0

    for job in matched:
        try:
            print(f"  Filling: {job['title']} @ {job['company']}...")
            result = fill_ats_keywords(client, job, resume)

            update_job(job["id"], {
                "tailored_bullets": json.dumps(result.get("updated_bullets", {})),
                "status": "ats_filled"
            })

            added = result.get("keywords_added", [])
            print(f"    Keywords added: {', '.join(added[:4]) if added else 'none needed'}")
            processed += 1
            time.sleep(0.5)

        except Exception as e:
            print(f"  Error {job['title']}: {e}")
            update_job(job["id"], {"status": "ats_filled", "tailored_bullets": "{}"})

    print(f"\n  ATS fill done: {processed} jobs processed")
    return processed


if __name__ == "__main__":
    init_db()
    asyncio.run(run_ats_filler())