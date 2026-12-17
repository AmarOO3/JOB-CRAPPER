
import console_utf8  # noqa: F401  (UTF-8 safe printing on Windows)
#!/usr/bin/env python3
"""
resume_parser.py — Extracts an updated resume PDF into resume.json.

Two-pass Gemini approach, matching the "never invent" discipline already used
in ats_filler.py / resume_tailor.py:

  Pass 1 (extract): pull LITERAL text spans out of the PDF — bullets, titles,
                     dates, skill lists — with zero restructuring or inference.
  Pass 2 (structure): map those literal spans into the resume.json schema,
                     using the CURRENT resume.json as a template so fields
                     that don't exist in a PDF (target_roles, job_preferences)
                     carry over untouched instead of being guessed.

Nothing is written to resume.json directly. Every run produces a draft +
a diff against the current file, so you review before anything is applied.

Usage:
    /usr/bin/python3 resume_parser.py path/to/updated_resume.pdf
    # review resume_parsed_draft.json + the printed diff, edit if needed, then:
    /usr/bin/python3 resume_parser.py path/to/updated_resume.pdf --apply
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

import pdfplumber
from dotenv import load_dotenv
from google import genai

load_dotenv()

RESUME_JSON_PATH = Path("resume.json")
DRAFT_PATH = Path("resume_parsed_draft.json")
GEMINI_MODEL = "gemini-2.5-flash"


# ---------------------------------------------------------------------------
# Pass 0 — raw text extraction
# ---------------------------------------------------------------------------

def extract_pdf_text(pdf_path: str) -> str:
    text_parts = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            text_parts.append(page.extract_text() or "")
    return "\n".join(text_parts)


def clean_json_response(raw: str) -> str:
    """Same cleaning approach as scorer.py — strip <think> tags / fences."""
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL)
    raw = re.sub(r"```json|```", "", raw)
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"No JSON object found in model response:\n{raw[:500]}")
    return raw[start : end + 1]


def call_gemini(client, prompt: str) -> dict:
    response = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
    return json.loads(clean_json_response(response.text))


# ---------------------------------------------------------------------------
# Pass 1 — literal extraction only
# ---------------------------------------------------------------------------

def pass_one_extract(client, raw_text: str) -> dict:
    prompt = f"""You are extracting literal text from a resume. Copy exact
wording. Do not summarise, do not invent, do not infer anything not
explicitly written on the page.

Return JSON with exactly this shape:
{{
  "contact_lines": ["literal lines containing name/email/phone/links"],
  "summary_text": "literal summary/objective paragraph, or empty string if none",
  "skills_lines": ["literal skill list lines/groups as written"],
  "project_blocks": ["literal text block per project, bullets included"],
  "experience_blocks": ["literal text block per job/role, bullets included"],
  "education_blocks": ["literal text block per degree/institution"]
}}

Resume text:
---
{raw_text}
---

Return ONLY the JSON object, nothing else."""
    return call_gemini(client, prompt)


# ---------------------------------------------------------------------------
# Pass 2 — structure into the resume.json schema
# ---------------------------------------------------------------------------

def pass_two_structure(client, extracted: dict, current_resume: dict) -> dict:
    carried_target_roles = current_resume.get("target_roles", [])
    carried_job_prefs = current_resume.get("job_preferences", {})

    prompt = f"""You are structuring already-extracted literal resume text
into a fixed JSON schema. Every value must trace back to the extracted text
below — never invent a number, percentage, metric, or skill that isn't
explicitly present in it.

If a field cannot be confidently filled from the extracted text, add its
name (dot-path, e.g. "experience[0].bullets") to a top-level "_needs_review"
array and leave that field empty rather than guessing.

NOTE: "target_roles" and "job_preferences" below are pre-filled from the
existing profile — they don't come from a resume PDF. Keep them EXACTLY as
given.

Target schema (fill it from the extracted text):
{{
  "name": "", "title": "", "location": "", "email": "", "phone": "",
  "linkedin": "", "github": "",
  "summary": "",
  "skills": {{"frontend": [], "backend": [], "ai_ml": [], "automation": [], "databases": [], "tools": []}},
  "projects": [{{"name": "", "description": "", "bullets": [], "tech": [], "link": ""}}],
  "experience": [{{"company": "", "role": "", "type": "", "bullets": []}}],
  "education": [{{"institution": "", "degree": "", "field": "", "year": "", "cgpa": ""}}],
  "target_roles": {json.dumps(carried_target_roles)},
  "job_preferences": {json.dumps(carried_job_prefs)},
  "_needs_review": []
}}

Extracted literal text (from pass 1):
{json.dumps(extracted, indent=2)}

Return ONLY the JSON object, nothing else."""
    return call_gemini(client, prompt)


# ---------------------------------------------------------------------------
# Diff for human review
# ---------------------------------------------------------------------------

def diff_summary(old: dict, new: dict) -> str:
    lines = []

    def show(label, old_val, new_val):
        if old_val != new_val:
            lines.append(f"\n--- {label} ---")
            lines.append(f"OLD: {old_val}")
            lines.append(f"NEW: {new_val}")

    for field in ("name", "title", "location", "email", "phone", "summary", "skills"):
        show(field, old.get(field), new.get(field))

    old_exp = {e.get("company"): e for e in old.get("experience", [])}
    new_exp = {e.get("company"): e for e in new.get("experience", [])}
    for company in set(old_exp) | set(new_exp):
        show(f"experience[{company}]", old_exp.get(company), new_exp.get(company))

    old_proj = {p.get("name"): p for p in old.get("projects", [])}
    new_proj = {p.get("name"): p for p in new.get("projects", [])}
    for name in set(old_proj) | set(new_proj):
        show(f"projects[{name}]", old_proj.get(name), new_proj.get(name))

    show("education", old.get("education"), new.get("education"))

    return "\n".join(lines) if lines else "No differences found."


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf_path", help="Path to the updated resume PDF")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write resume_parsed_draft.json into resume.json after you've reviewed it",
    )
    args = parser.parse_args()

    if args.apply:
        if not DRAFT_PATH.exists():
            print(f"No draft found at {DRAFT_PATH}. Run without --apply first.")
            sys.exit(1)
        draft = json.loads(DRAFT_PATH.read_text(encoding="utf-8"))
        if draft.get("_needs_review"):
            print("WARNING: draft still has fields flagged for review:")
            for field in draft["_needs_review"]:
                print(f"  - {field}")
            if input("Apply anyway? [y/N] ").strip().lower() != "y":
                print("Aborted. Edit resume_parsed_draft.json and re-run --apply.")
                sys.exit(0)
        draft.pop("_needs_review", None)
        RESUME_JSON_PATH.write_text(json.dumps(draft, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Applied. {RESUME_JSON_PATH} updated.")
        return

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key and Path("config.json").exists():
        api_key = json.loads(Path("config.json").read_text(encoding="utf-8")).get("gemini_api_key")
    if not api_key:
        print("No Gemini API key found in .env or config.json.")
        sys.exit(1)

    client = genai.Client(api_key=api_key)

    current_resume = {}
    if RESUME_JSON_PATH.exists():
        current_resume = json.loads(RESUME_JSON_PATH.read_text(encoding="utf-8"))
    else:
        print("Note: no existing resume.json found — target_roles/job_preferences will be empty.")

    print(f"Extracting text from {args.pdf_path} ...")
    raw_text = extract_pdf_text(args.pdf_path)

    print("Pass 1: literal extraction ...")
    extracted = pass_one_extract(client, raw_text)

    print("Pass 2: structuring into resume.json schema ...")
    structured = pass_two_structure(client, extracted, current_resume)

    DRAFT_PATH.write_text(json.dumps(structured, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nDraft written to {DRAFT_PATH}\n")

    if structured.get("_needs_review"):
        print("Fields flagged for manual review (left blank, not guessed):")
        for field in structured["_needs_review"]:
            print(f"  - {field}")
        print()

    print(diff_summary(current_resume, structured))
    print(f"\nReview {DRAFT_PATH}, edit if needed, then run:")
    print(f"  /usr/bin/python3 resume_parser.py {args.pdf_path} --apply")


if __name__ == "__main__":
    main()