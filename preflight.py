"""
preflight.py — Check everything the agent needs BEFORE running it for real.

    python preflight.py

Every check is independent, so one failure doesn't hide the rest. Nothing here
writes to your database, sends mail, or spends more than a few tokens.

Exit code 0 = ready to run agent.py. 1 = something needs fixing.
"""

import console_utf8  # noqa: F401  (UTF-8 safe printing on Windows)

import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).parent
results = []


def check(name):
    """Decorator: run a check, catch anything, record pass/warn/fail."""
    def wrap(fn):
        try:
            ok, detail = fn()
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {e}"
        results.append((ok, name, detail))
        mark = {True: "OK  ", False: "FAIL", None: "WARN"}[ok]
        print(f"  [{mark}] {name}" + (f" — {detail}" if detail else ""))
        return fn
    return wrap


def load_json(filename):
    path = ROOT / filename
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def cfg_or_env(cfg, *keys, env=None):
    """Config value first, then .env — the agent reads both, so check both."""
    node = cfg or {}
    for k in keys:
        if not isinstance(node, dict):
            return os.getenv(env, "") if env else ""
        node = node.get(k, {})
    value = node if isinstance(node, str) else ""
    return value or (os.getenv(env, "") if env else "")


print("\n" + "=" * 58)
print("JOB AGENT — PREFLIGHT")
print("=" * 58 + "\n")

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except Exception:
    pass

CFG = load_json("config.json")
RESUME = load_json("resume.json")


# ── 1. Environment ────────────────────────────────────────────
print("Environment")


@check("Python 3.9 or newer")
def _py():
    v = sys.version_info
    return (v >= (3, 9), f"running {v.major}.{v.minor}.{v.micro}")


@check("Required packages installed")
def _pkgs():
    missing = []
    for mod, pkg in [
        ("groq", "groq"), ("google.genai", "google-genai"),
        ("playwright", "playwright"), ("docx", "python-docx"),
        ("bs4", "beautifulsoup4"), ("pydantic", "pydantic"),
        ("requests", "requests"), ("dotenv", "python-dotenv"),
    ]:
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    if missing:
        return (False, "missing: " + ", ".join(missing) +
                "  → pip install -r requirements.txt")
    return (True, "all present")


@check("Playwright Chromium downloaded")
def _pw():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(headless=True)
            b.close()
            return (True, "launches")
        except Exception as e:
            if "Executable doesn't exist" in str(e) or "playwright install" in str(e):
                return (False, "not installed → python -m playwright install chromium")
            raise


# ── 2. Your files ─────────────────────────────────────────────
print("\nYour files")


@check("config.json exists and parses")
def _cfg():
    if CFG is None:
        return (False, "missing → copy config.example.json to config.json")
    return (True, "")


@check("resume.json exists and parses")
def _res():
    if RESUME is None:
        return (False, "missing → copy resume.example.json to resume.json")
    return (True, "")


@check("resume.json has the fields the scorer reads")
def _res_fields():
    if RESUME is None:
        return (None, "skipped, no resume.json")
    empty = [f for f in ("name", "title", "summary", "target_roles")
             if not RESUME.get(f)]
    if empty:
        return (False, "still blank: " + ", ".join(empty))
    n_proj = len([p for p in RESUME.get("projects", []) if p.get("name")])
    n_exp = len([e for e in RESUME.get("experience", []) if e.get("company")])
    return (True, f"{n_proj} projects, {n_exp} roles — every resume it writes "
                  f"is built from these, so they must be true")


@check("Search keywords are yours, not the examples")
def _kw():
    if CFG is None:
        return (None, "skipped, no config.json")
    kws = CFG.get("job_search", {}).get("keywords", [])
    if not kws:
        return (False, "no keywords set")
    if any(k.strip().upper().startswith("EXAMPLE") for k in kws):
        return (False, "still the EXAMPLE placeholders")
    return (True, f"{len(kws)} keywords")


# ── 3. Credentials ────────────────────────────────────────────
print("\nCredentials (these cost one tiny call each)")


@check("Groq key works, and a usable model exists")
def _groq():
    key = (CFG or {}).get("groq_api_key") or os.getenv("GROQ_API_KEY", "")
    if not key:
        return (False, "no key → console.groq.com/keys")
    from groq import Groq
    client = Groq(api_key=key)
    served = {m.id for m in client.models.list().data}
    import scorer
    wanted = scorer._model_candidates()
    usable = [m for m in wanted if m in served]
    if not usable:
        sample = ", ".join(sorted(served)[:4])
        return (False, f"none of {wanted} is served. Available includes: {sample}")
    print(f"         served by this key: {', '.join(sorted(served))}")
    head = wanted[0]
    if usable[0] != head:
        return (None, f"will use {usable[0]} ({head} is not served)")
    return (True, f"will use {usable[0]}")


@check("Gemini key works")
def _gem():
    key = (CFG or {}).get("gemini_api_key") or os.getenv("GEMINI_API_KEY", "")
    if not key:
        return (None, "no key — company research will be skipped, rest still runs")
    from google import genai
    client = genai.Client(api_key=key)
    list(client.models.list())
    return (True, "responds")


@check("Gmail app password works")
def _mail():
    import smtplib
    user = cfg_or_env(CFG, "notifications", "gmail", env="YOUR_EMAIL")
    pw = cfg_or_env(CFG, "notifications", "gmail_app_password",
                    env="EMAIL_APP_PASSWORD")
    if not user or not pw:
        return (False, "not set — no daily email without it. "
                       "myaccount.google.com/apppasswords")
    if " " in pw.strip() and len(pw.replace(" ", "")) == 16:
        pw = pw.replace(" ", "")  # Google displays it in groups of four
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as s:
        s.login(user, pw)
    return (True, f"signed in as {user}")


@check("config.json and .env agree")
def _sync():
    pairs = [
        ("groq_api_key", "GROQ_API_KEY", (CFG or {}).get("groq_api_key")),
        ("gemini_api_key", "GEMINI_API_KEY", (CFG or {}).get("gemini_api_key")),
    ]
    clashes = []
    for cfg_key, env_key, cfg_val in pairs:
        env_val = os.getenv(env_key, "")
        if cfg_val and env_val and cfg_val != env_val:
            clashes.append(f"{cfg_key} differs from {env_key}")
    if clashes:
        return (None, "; ".join(clashes) + " — different modules read different "
                                           "ones, so keep them identical")
    return (True, "")


# ── 4. Reachability ───────────────────────────────────────────
print("\nNetwork")


@check("Job board APIs reachable")
def _apis():
    import requests
    out = []
    for name, url in [("Remotive", "https://remotive.com/api/remote-jobs?limit=1"),
                      ("Arbeitnow", "https://www.arbeitnow.com/api/job-board-api")]:
        try:
            r = requests.get(url, timeout=15)
            out.append(f"{name} {r.status_code}")
        except Exception as e:
            out.append(f"{name} unreachable ({type(e).__name__})")
    ok = all("200" in o for o in out)
    return (ok if ok else None, ", ".join(out))


# ── 5. Storage ────────────────────────────────────────────────
print("\nStorage")


@check("Database can be created and written")
def _db():
    path = (CFG or {}).get("db_path") or os.getenv("DB_PATH", "jobs.db")
    con = sqlite3.connect(ROOT / path)
    con.execute("CREATE TABLE IF NOT EXISTS _preflight (x INTEGER)")
    con.execute("DROP TABLE _preflight")
    con.commit()
    con.close()
    return (True, path)


@check("Outputs folder writable")
def _out():
    d = ROOT / ((CFG or {}).get("outputs_dir") or os.getenv("OUTPUTS_DIR", "outputs"))
    d.mkdir(exist_ok=True)
    probe = d / ".preflight"
    probe.write_text("ok", encoding="utf-8")
    probe.unlink()
    return (True, str(d.name) + "/")


# ── Verdict ───────────────────────────────────────────────────
fails = [r for r in results if r[0] is False]
warns = [r for r in results if r[0] is None]

print("\n" + "=" * 58)
if fails:
    print(f"NOT READY — {len(fails)} blocking, {len(warns)} warnings\n")
    for _, name, detail in fails:
        print(f"  × {name}")
        if detail:
            print(f"      {detail}")
else:
    print(f"READY — {len(warns)} warnings")
    print("\n  python agent.py")
print("=" * 58 + "\n")

sys.exit(1 if fails else 0)
