"""Study tracker FastAPI app: bootstrap, static serving, and router registration.
All API routes live in the routers/ package."""

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

# Load .env so ANTHROPIC_API_KEY is available when running via uvicorn.
# Must run before the routers imports below — router modules read env vars
# (e.g. STUDY_PLANNER_DIR) at import time.
_env_path = Path(__file__).parent / ".env"
if _env_path.exists():
    for _line in _env_path.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ[_k.strip()] = _v.strip()

import database as db  # noqa: E402
# ── Ruflo integration ─────────────────────────────────────────
import ruflo_client as rc  # noqa: E402
from ruflo_routes import router as ruflo_router  # noqa: E402
from routers.catalog import router as catalog_router  # noqa: E402
from routers.sessions import router as sessions_router  # noqa: E402
from routers.dashboard import router as dashboard_router  # noqa: E402
from routers.daily_focus import router as daily_focus_router  # noqa: E402
from routers.minor_topics import router as minor_topics_router  # noqa: E402
from routers.notebooks import router as notebooks_router  # noqa: E402
from routers.planner.catalog import router as planner_catalog_router  # noqa: E402
from routers.planner.reflections import router as planner_reflections_router  # noqa: E402
from routers.planner.tasks import router as planner_tasks_router  # noqa: E402
from routers.planner.uploads import router as planner_uploads_router  # noqa: E402
from routers.planner.today import router as planner_today_router  # noqa: E402
from routers.past_papers import router as past_papers_router  # noqa: E402
from routers.quiz.mistakes import router as mistakes_router  # noqa: E402
from routers.quiz.notebook import router as notebook_quiz_router  # noqa: E402
from routers.quiz.focus import router as focus_quiz_router  # noqa: E402
from routers.quiz.integration import router as integration_quiz_router  # noqa: E402
from routers.wam import router as wam_router  # noqa: E402
from routers.todos import router as todos_router  # noqa: E402
from routers.obsidian import router as obsidian_router  # noqa: E402
from routers.life import router as life_router  # noqa: E402

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")
app.include_router(ruflo_router, prefix="/api/ruflo")
app.include_router(catalog_router)
app.include_router(sessions_router)
app.include_router(dashboard_router)
app.include_router(daily_focus_router)
app.include_router(minor_topics_router)
app.include_router(notebooks_router)
app.include_router(planner_catalog_router)
app.include_router(planner_reflections_router)
app.include_router(planner_tasks_router)
app.include_router(planner_uploads_router)
app.include_router(planner_today_router)
app.include_router(past_papers_router)
app.include_router(mistakes_router)
app.include_router(notebook_quiz_router)
app.include_router(focus_quiz_router)
app.include_router(integration_quiz_router)
app.include_router(wam_router)
app.include_router(todos_router)
app.include_router(obsidian_router)
app.include_router(life_router)


@app.on_event("startup")
def startup():
    # Idempotent schema setup — runs on every boot so new tables/columns are created
    # automatically (this was previously defined but never registered, so init_db
    # never ran and tables had to be created by hand).
    db.init_db()
    db.init_planner_table()
    db.init_wam_tables()
    db.init_todo_table()
    # ── Ruflo ──────────────────────────────────────────
    if rc.is_ruflo_available():
        print("✓ Ruflo connected")
    else:
        print("⚠ Ruflo not detected — running without agent orchestration")


@app.get("/")
def root():
    static = Path(__file__).parent / "static"
    css_v = int((static / "style.css").stat().st_mtime)
    html  = (static / "index.html").read_text()
    html  = html.replace('href="/static/style.css"', f'href="/static/style.css?v={css_v}"')

    def _bust_js(m):
        name = m.group(1)
        path = static / "js" / f"{name}.js"
        v = int(path.stat().st_mtime) if path.exists() else 0
        return f'src="/static/js/{name}.js?v={v}"'

    import re
    html = re.sub(r'src="/static/js/(\w+)\.js"', _bust_js, html)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})
