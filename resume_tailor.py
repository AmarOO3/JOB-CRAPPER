"""
resume_tailor.py — Generates tailored .docx resume + single combined application package
Changes:
1. Resume built from resume.json (your real content) — no invented metrics
2. Three files merged into one: application_package.txt
3. Cover letter uses Groq — no Gemini quota used here
4. ATS rewords bullets using ONLY content already in resume.json

Status: ats_filled → tailored
"""

import asyncio
import json
import os
import re
import time
import warnings
warnings.filterwarnings("ignore")

from pathlib import Path
from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from groq import Groq
from database import get_jobs_by_status, update_job, init_db
from dotenv import load_dotenv

load_dotenv()

OUTPUTS_DIR = "outputs"
def _groq_model() -> str:
    """Single source of truth for the Groq model (see scorer._model_candidates)."""
    from scorer import working_model
    return working_model()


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


def clean_json(text: str) -> str:
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
    text = text.strip()
    text = re.sub(r'^```json\s*', '', text)
    text = re.sub(r'^```\s*', '', text)
    text = re.sub(r'\s*```$', '', text)
    text = text.strip()
    start = text.find('{')
    end   = text.rfind('}') + 1
    if start >= 0 and end > start:
        return text[start:end]
    return text


def slugify(text: str) -> str:
    text = re.sub(r'[^\w\s-]', '', text.lower())
    return re.sub(r'[\s-]+', '_', text).strip('_')[:40]


# ─────────────────────────────────────────────────────────────
# RESUME .DOCX BUILDER
# Uses only real content from resume.json — nothing invented
# ─────────────────────────────────────────────────────────────

def build_resume_docx(resume: dict, tailored_bullets: dict, output_path: str):
    doc = Document()

    for section in doc.sections:
        section.top_margin    = Inches(0.6)
        section.bottom_margin = Inches(0.6)
        section.left_margin   = Inches(0.75)
        section.right_margin  = Inches(0.75)

    def add_section_header(title):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after  = Pt(1)
        run = p.add_run(title)
        run.bold = True
        run.font.size = Pt(11)
        run.font.color.rgb = RGBColor(30, 30, 30)
        hr = doc.add_paragraph()
        hr.paragraph_format.space_after = Pt(3)
        hr_run = hr.add_run("─" * 90)
        hr_run.font.size   = Pt(7)
        hr_run.font.color.rgb = RGBColor(180, 180, 180)

    def add_bullet(text):
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.space_after = Pt(1)
        run = p.add_run(text)
        run.font.size = Pt(10)

    def add_body(text, size=10, bold=False, color=None):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(1)
        run = p.add_run(text)
        run.font.size = Pt(size)
        run.bold = bold
        if color:
            run.font.color.rgb = RGBColor(*color)
        return p

    # ── Header ────────────────────────────────────────────────
    name_p = doc.add_paragraph()
    name_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    nr = name_p.add_run(resume["name"].upper())
    nr.bold = True
    nr.font.size = Pt(18)

    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_after = Pt(2)
    tr = title_p.add_run(resume["title"])
    tr.font.size = Pt(11)
    tr.font.color.rgb = RGBColor(70, 70, 70)

    contact_p = doc.add_paragraph()
    contact_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cr = contact_p.add_run(
        f"{resume['email']}  |  {resume['phone']}  |  "
        f"{resume['linkedin']}  |  {resume['github']}"
    )
    cr.font.size = Pt(9)
    cr.font.color.rgb = RGBColor(80, 80, 80)

    # ── Summary ───────────────────────────────────────────────
    add_section_header("PROFESSIONAL SUMMARY")
    add_body(resume["summary"])

    # ── Skills ────────────────────────────────────────────────
    add_section_header("TECHNICAL SKILLS")
    skills = resume["skills"]
    for label, items in [
        ("Frontend",   skills.get("frontend", [])),
        ("Backend",    skills.get("backend", [])),
        ("AI / ML",    skills.get("ai_ml", [])),
        ("Automation", skills.get("automation", [])),
        ("Databases",  skills.get("databases", [])),
        ("Tools",      skills.get("tools", [])),
    ]:
        if items:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(1)
            br = p.add_run(f"{label}: ")
            br.bold = True
            br.font.size = Pt(10)
            p.add_run(", ".join(items)).font.size = Pt(10)

    # ── Projects ──────────────────────────────────────────────
    add_section_header("PROJECTS")
    for project in resume["projects"]:
        p = doc.add_paragraph()
        p.paragraph_format.space_after  = Pt(1)
        p.paragraph_format.space_before = Pt(4)
        pnr = p.add_run(project["name"])
        pnr.bold = True
        pnr.font.size = Pt(10)
        tcr = p.add_run(f"  |  {', '.join(project['tech'])}")
        tcr.font.size = Pt(9)
        tcr.italic = True
        tcr.font.color.rgb = RGBColor(100, 100, 100)
        if project.get("link") and "your" not in project.get("link", ""):
            lr = p.add_run(f"  |  {project['link']}")
            lr.font.size = Pt(9)
            lr.font.color.rgb = RGBColor(0, 100, 200)

        # Use ATS-tailored bullets if available, else use your real bullets
        bullets = tailored_bullets.get(project["name"], project.get("bullets", []))
        for bullet in bullets:
            add_bullet(bullet)

    # ── Experience ────────────────────────────────────────────
    if resume.get("experience"):
        add_section_header("EXPERIENCE")
        for exp in resume["experience"]:
            p = doc.add_paragraph()
            p.paragraph_format.space_after  = Pt(1)
            p.paragraph_format.space_before = Pt(4)
            rr = p.add_run(f"{exp['role']} — {exp['company']}")
            rr.bold = True
            rr.font.size = Pt(10)
            tp = p.add_run(f"  ({exp['type']})")
            tp.font.size = Pt(9)
            tp.italic = True
            bullets = tailored_bullets.get(exp["company"], exp.get("bullets", []))
            for bullet in bullets:
                add_bullet(bullet)

    # ── Education ─────────────────────────────────────────────
    add_section_header("EDUCATION")
    for edu in resume["education"]:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(1)
        dr = p.add_run(edu["degree"])
        dr.bold = True
        dr.font.size = Pt(10)
        ir = p.add_run(
            f"\n{edu['institution']}, {edu['location']} — {edu['year']}"
        )
        ir.font.size = Pt(9)
        ir.font.color.rgb = RGBColor(80, 80, 80)

    doc.save(output_path)
    print(f"    Resume saved: {Path(output_path).name}")


# ─────────────────────────────────────────────────────────────
# COVER LETTER via Groq
# Strict rules: no invented metrics, no fake numbers
# ─────────────────────────────────────────────────────────────

def generate_cover_letter(client: Groq, job: dict, resume: dict) -> str:
    """
    Generate a 150-word cover letter.
    IMPORTANT: Only uses facts from the resume — never invents metrics.
    """
    # Pass real project descriptions so the model doesn't invent
    real_projects = ""
    for p in resume.get("projects", []):
        real_projects += f"\n- {p['name']}: {p['description']}"

    prompt = f"""Write a cover letter for {resume['name']} applying to this role.

CANDIDATE REAL BACKGROUND (use ONLY these facts, never invent numbers or metrics):
Location: {resume.get('location') or 'not stated'}
Projects:{real_projects}
Skills: {', '.join(resume['skills'].get('ai_ml', []) + resume['skills'].get('frontend', [])[:3])}
Experience: {resume['experience'][0]['company'] if resume.get('experience') else 'fresher'}

ROLE: {job['title']} at {job['company']}
LOCATION: {job['location']}
JD: {job['jd_text'][:1000] if job['jd_text'] else 'Not available'}

STRICT RULES:
- 150 words MAXIMUM
- NEVER invent percentages, metrics, or numbers not stated above
- NEVER say candidate is "based in" the job's city — they are in {resume.get('location') or 'their home city'}
- Reference the most relevant real project by name
- No clichés: no "excited", "passionate", "team player"
- End with: "I'd love to discuss how I can contribute"
- Return ONLY the cover letter body text, nothing else, no JSON"""

    from scorer import chat_text
    # chat_text already tries each candidate model and strips thinking tags.
    return chat_text(client, prompt, max_tokens=800)


# ─────────────────────────────────────────────────────────────
# COMBINED APPLICATION PACKAGE
# One file: company brief + job info + cover letter
# ─────────────────────────────────────────────────────────────

def build_application_package(job: dict, cover_letter: str, resume: dict) -> str:
    """Build one combined text file with everything the user needs."""
    # .get(key, default) returns None when the COLUMN EXISTS but is NULL, and
    # company_brief is always NULL here: research is stage 6, this is stage 5.
    # That None reached "\n".join and killed every package with
    # "sequence item N: expected str instance, NoneType found" — after the
    # resume and cover letter had already been written.
    reasons   = json.loads(job.get("score_reasons") or "[]")
    red_flags = json.loads(job.get("red_flags") or "[]")
    brief     = (job.get("company_brief")
                 or "Not researched yet — see company_brief.txt in this folder.")
    cover_letter = cover_letter or "(Cover letter generation failed. Write this one yourself.)"

    lines = [
        f"APPLICATION PACKAGE",
        f"{'='*60}",
        f"Job    : {job['title']}",
        f"Company: {job['company']}",
        f"Score  : {job['score']}/100",
        f"{'='*60}",
        "",
        "APPLY HERE",
        "-"*60,
        f"{job['url']}",
        "",
        "WHY THIS IS A GOOD MATCH",
        "-"*60,
    ]
    for r in reasons:
        lines.append(f"  ✓ {r}")

    if red_flags:
        lines += ["", "WATCH OUT FOR", "-"*60]
        for r in red_flags:
            lines.append(f"  ⚠ {r}")

    lines += [
        "",
        "COMPANY BRIEF",
        "-"*60,
        brief,
        "",
        "COVER LETTER",
        "-"*60,
        f"Subject: Application for {job['title']} — {resume['name']}",
        "",
        cover_letter,
        "",
        "="*60,
        "FILES IN THIS FOLDER",
        "  resume_tailored.docx  — attach this to your application",
        "  application_package.txt — this file",
        "="*60,
    ]

    return "\n".join("" if line is None else str(line) for line in lines)


# ─────────────────────────────────────────────────────────────
# MAIN RUNNER
# ─────────────────────────────────────────────────────────────

async def run_resume_tailor() -> int:
    jobs = get_jobs_by_status("ats_filled")

    if not jobs:
        print("  No ATS-filled jobs to tailor.")
        return 0

    print(f"\n  Generating packages for {len(jobs)} jobs...")
    client = Groq(api_key=get_groq_key())
    resume = load_resume()
    Path(OUTPUTS_DIR).mkdir(exist_ok=True)
    processed = 0

    for job in jobs:
        try:
            folder_name = slugify(f"{job['company']}_{job['title']}")
            folder_path = Path(OUTPUTS_DIR) / folder_name
            folder_path.mkdir(parents=True, exist_ok=True)

            print(f"  Building: {job['title']} @ {job['company']}...")

            # Load ATS tailored bullets
            tailored_bullets = {}
            if job.get("tailored_bullets"):
                try:
                    tailored_bullets = json.loads(job["tailored_bullets"])
                except Exception:
                    pass

            # 1. Tailored resume .docx
            resume_path = folder_path / "resume_tailored.docx"
            build_resume_docx(resume, tailored_bullets, str(resume_path))

            # 2. Cover letter via Groq
            try:
                cover_body = generate_cover_letter(client, job, resume)
                print(f"    Cover letter generated")
            except Exception as ce:
                print(f"    Cover letter error: {ce}")
                cover_body = f"Please write a cover letter for {job['title']} at {job['company']}."

            # 3. Combined application package (replaces 3 separate files)
            package_text = build_application_package(job, cover_body, resume)
            package_path = folder_path / "application_package.txt"
            package_path.write_text(package_text, encoding="utf-8")
            print(f"    Application package saved")

            update_job(job["id"], {
                "output_folder": str(folder_path),
                "cover_letter":  cover_body,
                "status":        "tailored"
            })

            processed += 1
            time.sleep(1)

        except Exception as e:
            print(f"  Error: {job['title']}: {e}")
            update_job(job["id"], {"status": "tailored"})

    print(f"\n  Done: {processed} packages in {OUTPUTS_DIR}/")
    return processed


if __name__ == "__main__":
    init_db()
    asyncio.run(run_resume_tailor())