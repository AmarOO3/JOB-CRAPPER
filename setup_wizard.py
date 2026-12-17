"""
setup_wizard.py — One-time setup for non-technical users
Run this ONCE: python setup_wizard.py
It asks plain English questions and writes everything automatically.
No terminal knowledge needed beyond running this one command.
"""

import console_utf8  # noqa: F401  (UTF-8 safe printing on Windows)

import json
import os
import sys

CONFIG_FILE = "config.json"


def ask(question: str, default: str = "") -> str:
    """Ask a question and return the answer. Shows default if user presses Enter."""
    if default:
        prompt = f"{question} [{default}]: "
    else:
        prompt = f"{question}: "
    answer = input(prompt).strip()
    return answer if answer else default


def ask_list(question: str, examples: list) -> list:
    """Ask for a comma-separated list."""
    print(f"\n{question}")
    print(f"Example: {', '.join(examples[:3])}")
    raw = input("Your keywords (comma separated): ").strip()
    if not raw:
        return examples
    return [k.strip() for k in raw.split(",") if k.strip()]


def print_header(text: str):
    print(f"\n{'='*50}")
    print(f"  {text}")
    print(f"{'='*50}")


def print_step(num: int, text: str):
    print(f"\n[Step {num}] {text}")
    print("-" * 40)


def run_wizard():
    print_header("JOB AGENT SETUP WIZARD")
    print("\nThis will take about 3 minutes.")
    print("Press Enter to keep the default value shown in [brackets].")

    config = {}

    # ── Step 1: Basic profile ─────────────────────────────────
    print_step(1, "Your basic details")
    config["profile"] = {
        "name":     ask("Your name", ""),
        "email":    ask("Your email address"),
        "phone":    ask("Your phone (with country code)", "+91"),
        "location": ask("Your city", "")
    }

    # ── Step 2: Gemini API key ────────────────────────────────
    print_step(2, "Gemini API Key (free)")
    print("Get yours free at: https://ai.google.dev")
    print("Click 'Get API key' → Create → Copy the key")
    config["gemini_api_key"] = ask("Paste your Gemini API key here")

    # ── Step 3: Gmail for notifications ──────────────────────
    print_step(3, "Gmail notifications")
    print("You'll receive daily job summaries in your Gmail.")
    print("\nTo get your App Password (2 minutes):")
    print("  1. Go to: myaccount.google.com/security")
    print("  2. Turn ON 2-Step Verification if not already on")
    print("  3. Search 'App Passwords' on the same page")
    print("  4. Select: App = Mail, Device = Mac")
    print("  5. Click Generate — copy the 16-character password")

    gmail = ask("\nYour Gmail address")
    app_pass = ask("Your Gmail App Password (16 characters with spaces)")

    config["notifications"] = {
        "gmail": gmail,
        "gmail_app_password": app_pass,
        "whatsapp_phone": "",
        "whatsapp_apikey": ""
    }

    # ── Step 4: Job search keywords ───────────────────────────
    print_step(4, "What jobs are you looking for?")
    default_keywords = [
        "React developer",
        "Full stack developer Python",
        "AI engineer",
        "Frontend developer",
        "Software developer fresher"
    ]
    config["job_search"] = {}
    config["job_search"]["keywords"] = ask_list(
        "Enter the job titles you want to search for:",
        default_keywords
    )

    # ── Step 5: Preferences ───────────────────────────────────
    print_step(5, "Job preferences")
    locations_raw = ask(
        "Preferred locations (comma separated)",
        "India, Remote"
    )
    config["job_search"]["locations"] = [
        l.strip() for l in locations_raw.split(",")
    ]

    min_score = ask("Minimum match score to apply (0-100)", "70")
    config["job_search"]["min_score"] = int(min_score)
    config["job_search"]["max_applications_per_day"] = 15

    avoid_raw = ask(
        "Companies to avoid (comma separated)",
        "TCS, Wipro, Infosys, Cognizant, HCL"
    )
    config["job_search"]["avoid_companies"] = [
        c.strip() for c in avoid_raw.split(",")
    ]

    config["job_search"]["avoid_keywords"] = [
        "5+ years", "7+ years", "10+ years", "senior only"
    ]

    # ── Save config ───────────────────────────────────────────
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)

    print(f"\n{'='*50}")
    print("✅ Setup complete! Config saved to config.json")
    print(f"{'='*50}")
    print("\nYou're ready to run the agent:")
    print("  python agent.py")
    print("\nTo see your job matches:")
    print("  python tracker.py stats")
    print("  python tracker.py top")


if __name__ == "__main__":
    # If config already exists, ask before overwriting
    if os.path.exists(CONFIG_FILE):
        answer = input("Config already exists. Overwrite? (y/n): ").strip().lower()
        if answer != "y":
            print("Keeping existing config. Exiting.")
            sys.exit(0)

    run_wizard()