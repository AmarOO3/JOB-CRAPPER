"""
scorer.py — Scores jobs using Groq (Qwen 3.8-27B)

The scoring prompt is built from resume.json (skills, projects, experience,
target roles, preferences) and config.json, so it scores jobs for whoever's
profile is loaded. Nothing about a specific person is hardcoded here.

Optional config.json setting (under "job_search"):
  "candidate_experience": "fresher / entry level (0-2 years)"
Tells the scorer which seniority is a good fit.

Status: new → scored
"""

import json
import os
import re
import time
import warnings
warnings.filterwarnings("ignore")

from groq import Groq
from database import get_jobs_by_status, update_job, set_status, init_db
from dotenv import load_dotenv

load_dotenv()

DEFAULT_EXPERIENCE = "fresher / entry level (0-2 years)"


def load_config() -> dict:
    try:
        with open("config.json", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def load_resume() -> dict:
    try:
        with open("resume.json", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_groq_key() -> str:
    config = load_config()
    return config.get("groq_api_key") or os.getenv("GROQ_API_KEY", "")


def get_threshold() -> int:
    config = load_config()
    return config.get("job_search", {}).get("min_score", 60)


def clean_json(text: str) -> str:
    text = text.strip()
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
    text = re.sub(r'^```json\s*', '', text)
    text = re.sub(r'^```\s*', '', text)
    text = re.sub(r'\s*```$', '', text)
    text = text.strip()
    start = text.find('{')
    end = text.rfind('}') + 1
    if start >= 0 and end > start:
        return text[start:end]
    return text


# ─────────────────────────────────────────────────────────────
# PROMPT — built from resume.json + config.json
# ─────────────────────────────────────────────────────────────

def _join(items, limit=None) -> str:
    items = [str(i).strip() for i in (items or []) if i]
    if limit:
        items = items[:limit]
    return ", ".join(items)


def get_candidate_name(resume: dict = None, config: dict = None) -> str:
    resume = load_resume() if resume is None else resume
    config = load_config() if config is None else config
    return resume.get("name") or config.get("profile", {}).get("name") or "the candidate"


def build_profile(resume: dict, config: dict) -> str:
    """Turn resume.json into a compact text profile for the scoring prompt."""
    name = get_candidate_name(resume, config)
    prefs = resume.get("job_preferences")
    prefs = prefs if isinstance(prefs, dict) else {}
    lines = []

    header = name
    if resume.get("title"):
        header += f", {resume['title']}"
    lines.append(f"CANDIDATE: {header}")

    if resume.get("summary"):
        lines.append(f"SUMMARY: {str(resume['summary'])[:400]}")

    skills = resume.get("skills")
    skill_lines = []
    if isinstance(skills, dict):
        for group, items in skills.items():
            if items:
                skill_lines.append(f"- {group}: {_join(items)}")
    elif isinstance(skills, list) and skills:
        skill_lines.append(f"- {_join(skills)}")
    if skill_lines:
        lines.append("SKILLS:")
        lines.extend(skill_lines)

    projects = [p for p in (resume.get("projects") or []) if isinstance(p, dict)]
    if projects:
        lines.append("PROJECTS:")
        for p in projects[:6]:
            desc = str(p.get("description", ""))[:150]
            lines.append(f"- {p.get('name', 'Project')}" + (f": {desc}" if desc else ""))

    experience = [e for e in (resume.get("experience") or []) if isinstance(e, dict)]
    if experience:
        lines.append("EXPERIENCE:")
        for e in experience[:4]:
            kind = f" ({e['type']})" if e.get("type") else ""
            lines.append(f"- {e.get('role', '')} at {e.get('company', '')}{kind}".strip())

    education = [e for e in (resume.get("education") or []) if isinstance(e, dict)]
    if education:
        e = education[0]
        lines.append("EDUCATION: " + _join([e.get("degree"), e.get("institution"), e.get("year")]))

    location = resume.get("location") or config.get("profile", {}).get("location") or ""
    open_to = prefs.get("locations") or config.get("job_search", {}).get("locations") or []
    if location or open_to:
        text = f"LOCATION: {location or 'not stated'}"
        if open_to:
            text += f" — open to {_join(open_to)}"
        lines.append(text)

    if resume.get("target_roles"):
        lines.append(f"TARGET ROLES: {_join(resume['target_roles'])}")
    if resume.get("preferred_stack_keywords"):
        lines.append(f"PREFERRED STACK KEYWORDS: {_join(resume['preferred_stack_keywords'])}")
    if prefs.get("company_types"):
        lines.append(f"PREFERRED COMPANY TYPES: {_join(prefs['company_types'])}")
    if prefs.get("avoid"):
        lines.append(f"AVOID: {_join(prefs['avoid'])}")

    return "\n".join(lines)


RESPONSE_FORMAT = """Return ONLY valid JSON:
{
  "score": <0-100>,
  "reasons": ["reason1", "reason2"],
  "red_flags": ["flag1"],
  "seniority_fit": "fresher-friendly|mid-level|senior-only",
  "stack_overlap": ["tech1", "tech2"],
  "apply_recommendation": true
}"""


def build_system_prompt(resume: dict = None, config: dict = None) -> str:
    resume = load_resume() if resume is None else resume
    config = load_config() if config is None else config
    name = get_candidate_name(resume, config)
    level = config.get("job_search", {}).get("candidate_experience") or DEFAULT_EXPERIENCE
    profile = build_profile(resume, config)

    guide = f"""You are a job match scorer for {name}.

{profile}
EXPERIENCE LEVEL: {level}

SCORING GUIDE — be reasonable, not harsh:
90-100: Perfect fit — the candidate's exact stack, suitable seniority, good company
75-89:  Strong fit — most skills match, reasonable company
60-74:  Good fit — core skills present, worth applying
40-59:  Partial — some overlap but significant gaps
0-39:   Poor — wrong stack entirely or seniority far above the candidate

SCORE HIGH (75+) when:
- The role uses technologies in the candidate's skills, projects, target roles or preferred stack keywords
- The seniority matches the candidate's experience level ({level})
- Startup, product company, or interesting domain
- Remote or hybrid available, or the location matches

SCORE LOW (below 40) when:
- The job explicitly requires much more experience than {level}
- The core stack has no overlap with the candidate's skills, or matches the AVOID list above
- Mass IT recruitment (generic service roles)
- Very senior title (Lead, Principal, Architect, Manager, Director) for a candidate at {level}

IMPORTANT: A role that partly matches is still worth 60-70. Don't be overly harsh.
A job that doesn't mention every skill is still a 70+ if it matches several of the candidate's core skills.

"""
    return guide + RESPONSE_FORMAT


# ── Model selection ───────────────────────────────────────────
# The original hard-coded "qwen/qwen3.8-27b", which Groq does not serve; every
# scoring call failed with model_not_found and the pipeline produced nothing.
# Order: config.json "groq_model" first, then models Groq currently lists.
_FALLBACK_MODELS = [
    "openai/gpt-oss-20b",        # confirmed served by this key
    "openai/gpt-oss-120b",
    "llama-3.3-70b-versatile",   # not reasoning models: clean JSON, no preamble
    "llama-3.1-8b-instant",
    "qwen/qwen3-32b",
]

# Reasoning models spend the token budget thinking before they answer, which
# truncated every score at max_tokens=600. Hold their reasoning down.
_REASONING_EFFORT = {
    "qwen/qwen3-32b": "none",
    "openai/gpt-oss-120b": "low",
    "openai/gpt-oss-20b": "low",
}
_WORKING_MODEL = None


def working_model() -> str:
    """The model this process has already scored with, else the best guess.

    ats_filler and resume_tailor used to take _model_candidates()[0], which is
    whatever config names — and config can name a model this key is not served.
    Once the scorer has pinned one that answers, everyone should use that.
    """
    return _WORKING_MODEL or _model_candidates()[0]


def _model_candidates() -> list:
    if _WORKING_MODEL:
        return [_WORKING_MODEL]
    configured = load_config().get("groq_model")
    ordered = ([configured] if configured else []) + _FALLBACK_MODELS
    seen, out = set(), []
    for m in ordered:
        if m and m not in seen:
            seen.add(m)
            out.append(m)
    return out


def _remember_working_model(name: str) -> None:
    """Pin the first model that answers, and write it to config.json.

    Without persisting it, a run where stage 3 has nothing to score leaves
    _WORKING_MODEL unset, and stages 4 and 5 fall back to candidates[0] — which
    on this key is a model Groq does not serve, so every cover letter 404s.
    """
    global _WORKING_MODEL
    if _WORKING_MODEL == name:
        return
    _WORKING_MODEL = name
    print(f"  Groq model: {name}")
    try:
        import pathlib
        p = pathlib.Path(__file__).parent / "config.json"
        cfg = json.loads(p.read_text(encoding="utf-8"))
        if cfg.get("groq_model") != name:
            cfg["groq_model"] = name
            p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    except Exception:
        pass  # a read-only config must not break a run


def chat_text(client: Groq, prompt: str, max_tokens: int = 800) -> str:
    """Plain-text completion with the same model fallback as scoring.

    resume_tailor used to call a single hardcoded model for the cover letter,
    so when that model was not served every letter failed with a 404 while the
    resume beside it saved fine.
    """
    last_error = None
    for model_name in _model_candidates():
        kwargs = {
            "model": model_name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.6,
            "max_tokens": max_tokens,
        }
        effort = _REASONING_EFFORT.get(model_name)
        if effort:
            kwargs["reasoning_effort"] = effort
        try:
            response = client.chat.completions.create(**kwargs)
        except Exception as e:
            text = str(e).lower()
            if "model" in text and ("not" in text or "404" in text or "decommission" in text):
                last_error = e
                continue
            if "reasoning" in text or "unsupported" in text:
                kwargs.pop("reasoning_effort", None)
                response = client.chat.completions.create(**kwargs)
            else:
                raise
        _remember_working_model(model_name)
        content = (response.choices[0].message.content or "").strip()
        content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
        if content:
            return content
        last_error = ValueError(f"{model_name} returned an empty reply")
    raise RuntimeError(f"No usable Groq model for text. Last error: {last_error}")


def score_job(client: Groq, job: dict, system_prompt: str = None) -> dict:
    system_prompt = system_prompt or build_system_prompt()
    prompt = f"""{system_prompt}

JOB TO SCORE:
Title: {job['title']}
Company: {job['company']}
Location: {job['location']}
Platform: {job['platform']}
Salary: {job.get('salary', 'Not specified')}

Description:
{job['jd_text'][:2000] if job['jd_text'] else 'No JD available — score based on title and company name only.'}

Score this job for the candidate described above. Return only the JSON object."""

    last_error = None
    for model_name in _model_candidates():
        try:
            parsed = _ask_for_json(client, model_name, prompt)
            _remember_working_model(model_name)
            return parsed
        except _ModelUnavailable as e:
            last_error = e
            continue
    raise RuntimeError(
        f"No usable Groq model. Tried {_model_candidates()}. Last error: {last_error}"
    )


class _ModelUnavailable(Exception):
    """This model is not served by this key — try the next candidate."""


def _ask_for_json(client: Groq, model_name: str, prompt: str) -> dict:
    """One scoring call, with the two failure modes that actually happen handled.

    Originally this asked for JSON in the prompt alone, with max_tokens=600 and
    no retry. Against a reasoning model that produced 'Expecting value: line 1
    column 1' (the reply was reasoning, not JSON) and 'Unterminated string'
    (the JSON was cut off mid-token) on every single job, so every score
    landed as 0.
    """
    kwargs = {
        "model": model_name,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1,
        "max_tokens": 1500,
        "response_format": {"type": "json_object"},
    }
    effort = _REASONING_EFFORT.get(model_name)
    if effort:
        kwargs["reasoning_effort"] = effort

    for attempt in (1, 2):
        try:
            response = client.chat.completions.create(**kwargs)
        except Exception as e:
            text = str(e).lower()
            if "model" in text and ("not" in text or "404" in text or "decommission" in text):
                raise _ModelUnavailable(f"{model_name}: {e}") from None
            # Some models reject response_format or reasoning_effort. Drop the
            # optional arguments once and try the plain call.
            if attempt == 1 and ("response_format" in text or "reasoning" in text
                                 or "json" in text or "unsupported" in text):
                kwargs.pop("response_format", None)
                kwargs.pop("reasoning_effort", None)
                continue
            raise

        content = response.choices[0].message.content or ""
        try:
            return json.loads(clean_json(content))
        except json.JSONDecodeError:
            if attempt == 1:
                # Truncated or prefixed with reasoning: give it more room and
                # say it plainly in the prompt.
                kwargs["max_tokens"] = 3000
                kwargs["messages"] = [{
                    "role": "user",
                    "content": prompt + "\n\nReturn the JSON object and nothing "
                                        "else. No explanation, no markdown fence.",
                }]
                continue
            finish = getattr(response.choices[0], "finish_reason", "?")
            raise ValueError(
                f"{model_name} returned unparseable JSON (finish_reason={finish}, "
                f"{len(content)} chars): {content[:160]!r}"
            ) from None


def run_scorer() -> dict:
    new_jobs = get_jobs_by_status("new")

    if not new_jobs:
        print("  No new jobs to score.")
        return {"scored": 0, "matched": 0, "errors": 0}

    threshold = get_threshold()
    resume = load_resume()
    config = load_config()
    if not resume:
        print("  WARNING: resume.json not found or empty — scores will not reflect any profile.")
    system_prompt = build_system_prompt(resume, config)

    print(f"\n  Scoring {len(new_jobs)} new jobs with Groq for {get_candidate_name(resume, config)}...")

    client = Groq(api_key=get_groq_key())
    scored = 0
    matched = 0
    errors = 0

    for job in new_jobs:
        try:
            print(f"  Scoring: {job['title']} @ {job['company']}...", end=" ", flush=True)
            result = score_job(client, job, system_prompt)

            update_job(job["id"], {
                "score": result["score"],
                "score_reasons": json.dumps(result.get("reasons", [])),
                "red_flags": json.dumps(result.get("red_flags", [])),
                "status": "scored"
            })

            scored += 1
            if result["score"] >= threshold:
                matched += 1
                overlap = ", ".join(result.get("stack_overlap", [])[:3])
                print(f"MATCH {result['score']}/100 ({overlap})")
            else:
                print(f"skip {result['score']}/100")

            time.sleep(0.5)

        except Exception as e:
            print(f"Error: {e}")
            errors += 1
            set_status(job["id"], "scored")
            update_job(job["id"], {"score": 0, "red_flags": json.dumps([str(e)])})

    print(f"\n  Scoring done: {scored} scored, {matched} matched (>={threshold}), {errors} errors")
    return {"scored": scored, "matched": matched, "errors": errors}


if __name__ == "__main__":
    init_db()
    results = run_scorer()
    print(results)