#!/bin/bash
# setup.sh — Run this ONCE to set up the entire project on your Mac
# Usage: bash setup.sh

echo "🤖 Setting up Job Agent..."

# 1. Create virtual environment
echo "\n[1/4] Creating virtual environment..."
python3 -m venv venv
source venv/bin/activate

# 2. Install dependencies
echo "\n[2/4] Installing dependencies..."
pip install -r requirements.txt

# 3. Install Playwright browsers
echo "\n[3/4] Installing Playwright browsers..."
playwright install chromium

# 4. Set up .env file
echo "\n[4/4] Setting up environment..."
if [ ! -f .env ]; then
    cp env.example .env
    echo "✅ Created .env file — OPEN IT and fill in your API keys before running"
else
    echo "✅ .env already exists"
fi

# 5. Initialize database
echo "\n[5/5] Initializing database..."
python3 -c "from database import init_db; init_db()"

echo "\n✅ Setup complete!"
echo "\nNext steps:"
echo "  1. Open .env and add your GEMINI_API_KEY"
echo "  2. Add your CALLMEBOT keys for WhatsApp"
echo "  3. Update resume.json with your real details"
echo "  4. Run: source venv/bin/activate && python agent.py"
