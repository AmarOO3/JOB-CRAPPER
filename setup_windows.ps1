# setup_windows.ps1 — one-time setup on Windows.
#
# The project shipped with setup.sh, which is bash and assumes a Mac. This is
# the same steps for PowerShell.
#
# Run it from the project folder:
#     powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1
#
# It never overwrites config.json, resume.json or .env if they already exist.

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Step($n, $text) { Write-Host "`n[$n] $text" -ForegroundColor Cyan }
function Good($text)     { Write-Host "    $text" -ForegroundColor Green }
function Warn($text)     { Write-Host "    $text" -ForegroundColor Yellow }

Write-Host "`nJob Agent — Windows setup" -ForegroundColor White
Write-Host ("=" * 46)

# ── 1. Python ────────────────────────────────────────────────
Step 1 "Checking Python"
$py = $null
foreach ($candidate in @("py -3", "python", "python3")) {
    try {
        $exe, $arg = $candidate.Split(" ", 2)
        $v = & $exe $arg --version 2>&1
        if ($LASTEXITCODE -eq 0) { $py = $candidate; Good "$v  (via '$candidate')"; break }
    } catch { }
}
if (-not $py) {
    Write-Host "    Python not found. Install it from python.org and tick" -ForegroundColor Red
    Write-Host "    'Add python.exe to PATH' during setup, then run this again." -ForegroundColor Red
    exit 1
}
$pyExe, $pyArg = $py.Split(" ", 2)
function Py { if ($pyArg) { & $pyExe $pyArg @args } else { & $pyExe @args } }

# ── 2. Virtual environment ───────────────────────────────────
Step 2 "Creating the virtual environment"
if (Test-Path ".\venv") {
    Good "venv already exists, reusing it"
} else {
    Py -m venv venv
    Good "created venv\"
}
$venvPy = Join-Path $PSScriptRoot "venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) { Write-Host "    venv looks broken — delete the venv folder and rerun." -ForegroundColor Red; exit 1 }

# ── 3. Dependencies ──────────────────────────────────────────
Step 3 "Installing packages (a few minutes the first time)"
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -r requirements.txt --quiet
Good "packages installed"

Step 4 "Downloading the Chromium browser Playwright drives"
& $venvPy -m playwright install chromium
Good "Chromium ready"

# ── 5. Your files ────────────────────────────────────────────
Step 5 "Setting up your files"
foreach ($pair in @(@("env.example", ".env"),
                    @("config.example.json", "config.json"),
                    @("resume.example.json", "resume.json"))) {
    $src, $dst = $pair
    if (Test-Path $dst)      { Good "$dst already exists, left alone" }
    elseif (Test-Path $src)  { Copy-Item $src $dst; Warn "created $dst from $src — open it and fill it in" }
}

# ── 6. Database ──────────────────────────────────────────────
Step 6 "Initialising the database"
& $venvPy -c "from database import init_db; init_db()"
Good "jobs.db ready"

# ── Done ─────────────────────────────────────────────────────
Write-Host "`n$("=" * 46)"
Write-Host "Setup done." -ForegroundColor Green
Write-Host @"

Next, in this order:

  1. Open config.json and resume.json and replace every FILL.
     You need three free credentials:
       Groq key     console.groq.com/keys
       Gemini key   aistudio.google.com/apikey
       Gmail app password   myaccount.google.com/apppasswords
       (turn on 2-step verification first, or the app-password page is hidden)

  2. Check everything before spending a real run:
       .\venv\Scripts\python.exe preflight.py

  3. When preflight says READY:
       .\venv\Scripts\python.exe agent.py

  Other things you can run:
       .\venv\Scripts\python.exe tracker.py top 10
       .\venv\Scripts\python.exe -m streamlit run streamlit_dashboard.py

"@
