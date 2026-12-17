"""
scraper.py — Multi-platform job scraper
Sources:
  1. LinkedIn      — Playwright (60 cards/search, working)
  2. Internshala   — Playwright (fresher-focused, India)
  3. Remotive      — Free JSON API (remote tech roles globally)
  4. Arbeitnow     — Free JSON API (remote tech roles, ATS-sourced)

Cutshort removed — requires paid Apify account, no free API.
Wellfound / Indeed / Naukri removed — blocked or dead.
"""

import asyncio
import json
import time
import random
import re
import warnings
warnings.filterwarnings("ignore")

import httpx
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
from database import insert_job, job_exists, init_db
from pathlib import Path
from datetime import datetime

TODAY = datetime.now().strftime("%Y-%m-%d")


def load_config() -> dict:
    try:
        with open("config.json", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {
            "job_search": {
                "keywords": ["React developer fresher", "AI engineer entry level"],
                "avoid_companies": ["TCS", "Wipro", "Infosys"],
                "avoid_keywords": ["5+ years", "Senior ", "Lead ", "Manager"]
            }
        }


def should_skip(title: str, company: str, config: dict) -> bool:
    avoid_companies = config["job_search"].get("avoid_companies", [])
    avoid_keywords  = config["job_search"].get("avoid_keywords", [])
    for c in avoid_companies:
        if c.lower() in company.lower():
            return True
    for kw in avoid_keywords:
        if kw.lower() in title.lower():
            return True
    return False


def safe_insert(job: dict, config: dict) -> bool:
    if should_skip(job["title"], job["company"], config):
        return False
    if job_exists(job["url"]):
        return False
    insert_job(job)
    return True


async def _get_text(element, selector: str) -> str:
    try:
        el = await element.query_selector(selector)
        if el:
            return await el.inner_text()
    except Exception:
        pass
    return ""


# ─────────────────────────────────────────────────────────────
# 1. LINKEDIN — Playwright
# ─────────────────────────────────────────────────────────────

def _linkedin_experience_param(config: dict) -> str:
    """LinkedIn experience filter, from config.json job_search.linkedin_experience_levels.
    Codes: 1 Internship, 2 Entry level, 3 Associate, 4 Mid-Senior, 5 Director, 6 Executive.
    Default "1,2" (internship + entry level). Use "" for no filter."""
    levels = config.get("job_search", {}).get("linkedin_experience_levels", "1,2")
    return f"&f_E={levels}" if levels else ""


def _linkedin_location(config: dict) -> str:
    """LinkedIn search location, from config.json job_search.linkedin_location."""
    location = config.get("job_search", {}).get("linkedin_location", "India")
    return location.replace(" ", "%20")


async def scrape_linkedin(page, query: str, config: dict) -> list:
    jobs = []
    search_url = (
        f"https://www.linkedin.com/jobs/search/"
        f"?keywords={query.replace(' ', '%20')}"
        f"&location={_linkedin_location(config)}&f_TPR=r86400{_linkedin_experience_param(config)}"
    )
    try:
        await page.goto(search_url, timeout=30000, wait_until="domcontentloaded")
        await asyncio.sleep(random.uniform(3, 5))
        for _ in range(3):
            await page.evaluate("window.scrollBy(0, 400)")
            await asyncio.sleep(random.uniform(0.8, 1.5))

        cards = await page.query_selector_all(
            ".base-card, .job-search-card, li.jobs-search-results__list-item"
        )
        print(f"  LinkedIn [{query}]: {len(cards)} cards")

        for card in cards[:10]:
            try:
                link_el = await card.query_selector(
                    "a.base-card__full-link, a[class*='result-card'], a[class*='job-card']"
                )
                if not link_el:
                    continue
                url = await link_el.get_attribute("href")
                if not url:
                    continue
                url = url.split("?")[0]

                title    = await _get_text(card, "h3, .base-search-card__title, .job-card-list__title")
                company  = await _get_text(card, "h4, .base-search-card__subtitle, .job-card-container__company-name")
                location = await _get_text(card, ".job-search-card__location, .job-card-container__metadata-item")

                if not title or not company:
                    continue

                job = {
                    "url": url, "platform": "linkedin",
                    "title": title.strip(), "company": company.strip(),
                    "location": location.strip() if location else "India",
                    "salary": None, "job_type": "full-time",
                    "jd_text": "", "posted_date": TODAY
                }
                inserted = safe_insert(job, config)
                if inserted:
                    jobs.append(job)
                    print(f"    + {title.strip()} @ {company.strip()}")
                elif should_skip(title, company, config):
                    print(f"    Skipped: {title.strip()} @ {company.strip()}")

            except Exception:
                continue

        await asyncio.sleep(random.uniform(2, 4))

    except PlaywrightTimeout:
        print(f"  LinkedIn timeout: {query}")
    except Exception as e:
        print(f"  LinkedIn error: {e}")

    return jobs


# ─────────────────────────────────────────────────────────────
# 2. INTERNSHALA — Playwright
# Best platform for Indian freshers and 0-2 year roles
# ─────────────────────────────────────────────────────────────

async def scrape_internshala(page, query: str, config: dict) -> list:
    jobs = []

    # Build search URL — Internshala jobs section
    slug = query.lower().strip()
    slug = re.sub(r'[^a-z0-9\s-]', '', slug)
    slug = re.sub(r'\s+', '-', slug).strip('-')
    search_url = f"https://internshala.com/jobs/{slug}-jobs/"

    try:
        await page.goto(search_url, timeout=30000, wait_until="domcontentloaded")
        await asyncio.sleep(random.uniform(3, 5))

        # Try multiple selectors — Internshala updates their CSS often
        cards = await page.query_selector_all(
            ".individual_internship, .job_listing_card, .internship_list_card_container"
        )

        if not cards:
            # Fallback to generic internship cards
            cards = await page.query_selector_all(
                "#internship_list .individual_internship"
            )

        print(f"  Internshala [{query}]: {len(cards)} cards")

        for card in cards[:10]:
            try:
                # Get job URL
                link_el = await card.query_selector(
                    "a.job-title-href, a[href*='/jobs/detail/'], a.view_detail_button"
                )
                if not link_el:
                    link_el = await card.query_selector("h3 a, .profile a")
                if not link_el:
                    continue

                href = await link_el.get_attribute("href")
                if not href:
                    continue
                url = f"https://internshala.com{href}" if href.startswith("/") else href

                title    = await _get_text(card, ".profile, .job-title, h3.job-title, .heading_4_5")
                company  = await _get_text(card, ".company_name, .company-name, .link_display_like_text")
                location = await _get_text(card, ".location_link, .locations, .location span")
                salary   = await _get_text(card, ".stipend, .salary, .stipend_container")

                if not title:
                    title_el = await card.query_selector("h3")
                    if title_el:
                        title = await title_el.inner_text()

                if not title:
                    continue

                company = company.strip() if company.strip() else "Company on Internshala"

                job = {
                    "url": url, "platform": "internshala",
                    "title": title.strip(), "company": company,
                    "location": location.strip() if location else "India",
                    "salary": salary.strip() if salary else None,
                    "job_type": "full-time", "jd_text": "",
                    "posted_date": TODAY
                }

                if safe_insert(job, config):
                    jobs.append(job)
                    print(f"    + {title.strip()} @ {company} (Internshala)")

            except Exception:
                continue

        await asyncio.sleep(random.uniform(2, 3))

    except Exception as e:
        print(f"  Internshala error: {e}")

    return jobs


# ─────────────────────────────────────────────────────────────
# 3. REMOTIVE — Free JSON API
# Remote tech jobs globally — no key, no login, never blocked
# ─────────────────────────────────────────────────────────────

def scrape_remotive(query: str, config: dict) -> list:
    jobs = []
    try:
        # Use only the search term — category filter limits results too much
        response = httpx.get(
            "https://remotive.com/api/remote-jobs",
            params={
                "category": "software-dev",
                "search": query,
                "limit": 20
            },
            timeout=15,
            headers={"User-Agent": "Mozilla/5.0"}
        )

        if response.status_code != 200:
            print(f"  Remotive [{query}]: HTTP {response.status_code}")
            return []

        listings = response.json().get("jobs", [])
        print(f"  Remotive [{query}]: {len(listings)} listings")

        for item in listings[:10]:
            try:
                title   = item.get("title", "")
                company = item.get("company_name", "")
                url     = item.get("url", "")
                salary  = item.get("salary", "")
                jd_html = item.get("description", "")
                jd      = BeautifulSoup(jd_html, "lxml").get_text()[:2000] if jd_html else ""
                tags    = " ".join(item.get("tags", []))

                if not title or not url:
                    continue

                job = {
                    "url": url, "platform": "remotive",
                    "title": title.strip(), "company": company.strip(),
                    "location": "Remote",
                    "salary": salary if salary else None,
                    "job_type": "remote",
                    "jd_text": (jd + " " + tags).strip(),
                    "posted_date": TODAY
                }

                if safe_insert(job, config):
                    jobs.append(job)
                    print(f"    + {title} @ {company} (Remotive)")

            except Exception:
                continue

    except Exception as e:
        print(f"  Remotive error: {e}")

    return jobs


# ─────────────────────────────────────────────────────────────
# 4. ARBEITNOW — Free JSON API
# ATS-sourced tech jobs — remote flag reliable
# Only include remote=True jobs (accessible to Indian developers)
# ─────────────────────────────────────────────────────────────

def scrape_arbeitnow(query: str, config: dict) -> list:
    jobs = []
    try:
        response = httpx.get(
            "https://www.arbeitnow.com/api/job-board-api",
            params={"search": query},
            timeout=15,
            headers={"User-Agent": "Mozilla/5.0"}
        )

        if response.status_code != 200:
            print(f"  Arbeitnow [{query}]: HTTP {response.status_code}")
            return []

        listings = response.json().get("data", [])
        remote_only = [j for j in listings if j.get("remote") is True]
        print(f"  Arbeitnow [{query}]: {len(listings)} total, {len(remote_only)} remote")

        for item in remote_only[:8]:
            try:
                title   = item.get("title", "")
                company = item.get("company_name", "")
                url     = item.get("url", "")
                jd_html = item.get("description", "")
                jd      = BeautifulSoup(jd_html, "lxml").get_text()[:2000] if jd_html else ""
                tags    = " ".join(item.get("tags", []))

                if not title or not url:
                    continue

                job = {
                    "url": url, "platform": "arbeitnow",
                    "title": title.strip(), "company": company.strip(),
                    "location": "Remote",
                    "salary": None, "job_type": "remote",
                    "jd_text": (jd + " " + tags).strip(),
                    "posted_date": TODAY
                }

                if safe_insert(job, config):
                    jobs.append(job)
                    print(f"    + {title} @ {company} (Arbeitnow)")

            except Exception:
                continue

    except Exception as e:
        print(f"  Arbeitnow error: {e}")

    return jobs


# ─────────────────────────────────────────────────────────────
# MAIN RUNNER
# ─────────────────────────────────────────────────────────────

async def run_scraper() -> int:
    config   = load_config()
    keywords = config["job_search"]["keywords"]
    total    = 0

    print(f"\n  Searching {len(keywords)} keywords across 4 platforms...")
    print(f"  Sources: LinkedIn, Internshala, Remotive, Arbeitnow")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"]
        )
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1440, "height": 900},
            locale="en-IN"
        )
        page = await context.new_page()

        for query in keywords:
            print(f"\n  Keyword: '{query}'")

            # LinkedIn
            li = await scrape_linkedin(page, query, config)
            total += len(li)
            await asyncio.sleep(random.uniform(2, 3))

            # Internshala
            ins = await scrape_internshala(page, query, config)
            total += len(ins)
            await asyncio.sleep(random.uniform(2, 3))

            # Remotive (no browser)
            rm = scrape_remotive(query, config)
            total += len(rm)

            # Arbeitnow (no browser)
            ab = scrape_arbeitnow(query, config)
            total += len(ab)

            await asyncio.sleep(random.uniform(3, 5))

        await browser.close()

    print(f"\n  Scraping complete — {total} new jobs added")
    return total


if __name__ == "__main__":
    init_db()
    total = asyncio.run(run_scraper())
    print(f"Total: {total}")