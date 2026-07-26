# Study Tracker

A personal study web app: quizzes, spaced-repetition review, focus sessions, a
dashboard, WAM tracking, and notebooks. Built with **FastAPI** (Python) and a
static HTML/JS front end.

## Running it

```bash
# 1. Create a virtual environment and install dependencies
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 2. Add your Anthropic API key (used for the AI features)
cp .env.example .env
# then edit .env and set ANTHROPIC_API_KEY

# 3. Start the server
uvicorn app:app --host 0.0.0.0 --port 8000
```

Then open <http://localhost:8000>.

> **Note:** This repo ships **code only** — no database. On first run the app
> starts with an empty database, so quizzes, topics, and history begin blank
> (that data is personal and isn't shared here).

## About the "Today" / planner tab

The **Today** tab reads a daily plan produced by a **separate local planner app**
(a Node.js tool that integrates Google Calendar + lecture PDFs) which is **not
included in this repo** — it holds private credentials and course material.

Without that planner, the Today tab will simply show *"No plan found"*. **Every
other feature works standalone.**
