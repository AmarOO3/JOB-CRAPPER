"""
research.py — Company research with a mini ReAct loop
For each tailored job, searches for recent company news and summarises it.

ReAct loop: search → read result → decide if enough → search more if not → summarise
This is the ONE module that uses ReAct because the path is variable.
Every other stage is sequential.

Reads:  jobs with status='tailored' from SQLite
Writes: company_brief to SQLite + company_brief.txt in output folder
Status: tailored → researched
"""

import os
import json
import time
import warnings
warnings.filterwarnings("ignore")

import httpx
from google import genai
from database import get_jobs_by_status, update_job, init_db
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()

def _gemini_key() -> str:
    """config.json first, then .env.

    This read used to be os.getenv only, at import time, so a key present in
    config.json but not in .env left company research silently keyless while
    every other stage worked. Read lazily and from both, like the other modules.
    """
    try:
        import json
        from pathlib import Path
        cfg_path = Path(__file__).parent / "config.json"
        if cfg_path.exists():
            key = json.loads(cfg_path.read_text(encoding="utf-8")).get("gemini_api_key")
            if key and "FILL" not in key:
                return key
    except Exception:
        pass
    return os.getenv("GEMINI_API_KEY", "")
MAX_SEARCH_ATTEMPTS = 3  # ReAct loop max iterations per company


# ─────────────────────────────────────────────────────────────
# DUCKDUCKGO SEARCH — free, no API key needed
# ─────────────────────────────────────────────────────────────

def duckduckgo_search(query: str) -> list[dict]:
    """
    Search DuckDuckGo and return top results.
    Uses DDG's instant answer API — completely free, no key needed.
    Returns list of {title, snippet, url}
    """
    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        }

        # DDG HTML search — most reliable free approach
        url = "https://html.duckduckgo.com/html/"
        params = {"q": query, "kl": "in-en"}

        response = httpx.post(
            url,
            data=params,
            headers=headers,
            timeout=10,
            follow_redirects=True
        )

        if response.status_code != 200:
            return []

        # Parse results from HTML
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(response.text, "lxml")

        results = []
        for result in soup.select(".result__body")[:5]:
            title_el   = result.select_one(".result__title")
            snippet_el = result.select_one(".result__snippet")
            link_el    = result.select_one(".result__url")

            title   = title_el.get_text(strip=True)   if title_el   else ""
            snippet = snippet_el.get_text(strip=True) if snippet_el else ""
            link    = link_el.get_text(strip=True)    if link_el    else ""

            if title or snippet:
                results.append({
                    "title": title,
                    "snippet": snippet,
                    "url": link
                })

        return results

    except Exception as e:
        print(f"    Search error: {e}")
        return []


# ─────────────────────────────────────────────────────────────
# REACT LOOP — reason → act → observe → repeat
# ─────────────────────────────────────────────────────────────

def research_company_react(client: genai.Client, company: str, role: str) -> str:
    """
    Mini ReAct loop for company research.
    
    Loop:
    1. Reason: what should I search for?
    2. Act: run the search
    3. Observe: is this enough info?
    4. If not enough → reason again → different search
    5. If enough → summarise into one paragraph
    
    Max 3 iterations to stay within free API limits.
    """
    collected_info = []
    attempts = 0

    print(f"    ReAct researching: {company}...")

    while attempts < MAX_SEARCH_ATTEMPTS:
        attempts += 1

        # ── REASON: decide what to search ─────────────────────
        if attempts == 1:
            query = f"{company} company 2025 2026 product funding"
        elif attempts == 2:
            query = f"{company} engineering team tech stack blog"
        else:
            query = f"{company} {role} startup India"

        # ── ACT: run the search ────────────────────────────────
        print(f"    Search {attempts}: '{query}'")
        results = duckduckgo_search(query)

        if results:
            # ── OBSERVE: collect what we found ─────────────────
            for r in results[:3]:
                if r["snippet"]:
                    collected_info.append(
                        f"Source: {r['title']}\n{r['snippet']}"
                    )

        # ── DECIDE: do we have enough? ─────────────────────────
        if len(collected_info) >= 3:
            print(f"    Enough info collected after {attempts} searches")
            break

        time.sleep(1)  # polite delay between searches

    # ── SUMMARISE: Gemini turns raw snippets into a brief ──────
    if not collected_info:
        return f"{company} — No recent information found. Research manually before interview."

    info_text = "\n\n".join(collected_info[:6])

    summary_prompt = f"""
You are helping a job applicant research a company before applying.

Company: {company}
Role they're applying for: {role}

Raw search results about this company:
{info_text}

Write ONE concise paragraph (4-5 sentences) covering:
1. What the company does (their product/service)
2. Recent news (funding, product launch, growth)
3. Tech stack or engineering culture if mentioned
4. Why this could be a good fit for a fresher developer

Keep it factual, based only on the search results above.
If information is missing, say so briefly. No fluff.
"""

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=summary_prompt
    )

    return response.text.strip()


# ─────────────────────────────────────────────────────────────
# MAIN RUNNER
# ─────────────────────────────────────────────────────────────

def run_research() -> int:
    """Research all tailored jobs. Returns count processed."""
    jobs = get_jobs_by_status("tailored")

    if not jobs:
        print("No tailored jobs to research.")
        return 0

    print(f"\n🔍 Researching {len(jobs)} companies...")
    client = genai.Client(api_key=_gemini_key())
    processed = 0

    for job in jobs:
        try:
            print(f"  {job['company']} — {job['title']}")

            brief = research_company_react(
                client,
                company=job["company"],
                role=job["title"]
            )

            # Save to database
            update_job(job["id"], {
                "company_brief": brief,
                "status": "researched"
            })

            # Save to output folder file
            if job.get("output_folder"):
                brief_path = Path(job["output_folder"]) / "company_brief.txt"
                brief_path.write_text(
                    f"COMPANY BRIEF: {job['company']}\n"
                    f"ROLE: {job['title']}\n"
                    f"{'='*50}\n\n"
                    f"{brief}\n\n"
                    f"{'='*50}\n"
                    f"Use this in your interview: 'I noticed that...'\n",
                    encoding="utf-8",
                )
                print(f"    Saved: {brief_path}")

                # Fold the brief into application_package.txt as well. The
                # package is assembled in stage 5, before this stage runs, so
                # without this the one file the user actually opens always said
                # the company had not been researched.
                try:
                    import json as _json
                    from resume_tailor import build_application_package, load_resume
                    pkg = Path(job["output_folder"]) / "application_package.txt"
                    if pkg.exists():
                        existing = pkg.read_text(encoding="utf-8")
                        cover = ""
                        if "COVER LETTER" in existing:
                            after = existing.split("COVER LETTER", 1)[1]
                            after = after.split("-" * 60, 1)[-1]
                            cover = after.split("=" * 60, 1)[0].strip()
                            if cover.startswith("Subject:"):
                                cover = cover.split("\n", 1)[-1].strip()
                        enriched = dict(job)
                        enriched["company_brief"] = brief
                        pkg.write_text(
                            build_application_package(enriched, cover, load_resume()),
                            encoding="utf-8",
                        )
                        print(f"    Package refreshed with the brief")
                except Exception as e:
                    print(f"    Could not refresh package: {e}")

            processed += 1
            time.sleep(2)  # delay between companies

        except Exception as e:
            print(f"  Error researching {job['company']}: {e}")
            update_job(job["id"], {
                "company_brief": f"Research failed: {e}",
                "status": "researched"
            })

    print(f"\nResearch complete: {processed} companies researched")
    return processed


if __name__ == "__main__":
    init_db()
    run_research()