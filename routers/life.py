"""Life dashboards over the Ascension Vault: Faith, Gym.

The vault stays the source of truth. These endpoints read specific notes and
return raw markdown sections (rendered client-side) plus parsed structure
where the UI needs interaction (track checkboxes, training-log entries).
Writes are precise and anchored: checkbox toggles rewrite a single line;
training-log entries insert at a known marker.
"""

import re
from datetime import date as dt_date
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from routers.obsidian import VAULT_DIR, _vault_path

router = APIRouter()

FAITH_PLAN_MD = "Faith/Reading/Plan.md"
FAITH_HABITS_MD = "Faith/Growth/Habits.md"
FAITH_QUESTIONS_MD = "Faith/Questions/Log.md"
GYM_PROGRAM_MD = "Gym/Programs/Current Program.md"
GYM_LOG_MD     = "Gym/Logs/Training Log.md"
GYM_DIET_MD    = "Gym/Diet/Meal Plan.md"


def _read(rel: str) -> str:
    p = _vault_path(rel)
    if not p.is_file():
        raise HTTPException(status_code=404, detail=f"{rel} not found in vault.")
    return p.read_text(errors="replace")


def _strip_frontmatter(md: str) -> str:
    if md.startswith("---"):
        end = md.find("\n---", 3)
        if end != -1:
            return md[end + 4:].lstrip("\n")
    return md


def _section(md: str, heading: str) -> str:
    """Return the body of `## heading` (or deeper) up to the next same-or-higher heading."""
    lines = md.split("\n")
    out, level, on = [], None, False
    for line in lines:
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            if on and len(m.group(1)) <= level:
                break
            if m.group(2).strip().lower().startswith(heading.lower()):
                on, level = True, len(m.group(1))
                continue
        if on:
            out.append(line)
    return "\n".join(out).strip()


# ── Faith ─────────────────────────────────────────────────────────────────────

@router.get("/api/life/faith")
def faith():
    plan      = _strip_frontmatter(_read(FAITH_PLAN_MD))
    habits    = _strip_frontmatter(_read(FAITH_HABITS_MD))
    questions = _strip_frontmatter(_read(FAITH_QUESTIONS_MD))

    book = ""
    bm = re.search(r"^##\s+Current book:?\s*(.+)$", plan, re.MULTILINE)
    if bm:
        book = bm.group(1).strip()

    return {
        "current_book": book,
        "current_book_md": _section(plan, "Current book"),
        "where_md":        _section(plan, "Where he is"),
        "reading_log_md":  _section(plan, "Log"),
        "rhythm_md":       _section(habits, "Current rhythm"),
        "to_build_md":     _section(habits, "What isn't"),
        "questions_md":    questions,
    }


# ── Gym ───────────────────────────────────────────────────────────────────────

_DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


@router.get("/api/life/gym")
def gym():
    program = _strip_frontmatter(_read(GYM_PROGRAM_MD))
    log     = _strip_frontmatter(_read(GYM_LOG_MD))
    diet    = _strip_frontmatter(_read(GYM_DIET_MD))

    # Today's session from the Weekly Schedule table
    weekday = _DAY_NAMES[dt_date.today().weekday()]
    today_session = None
    for line in _section(program, "Weekly Schedule").split("\n"):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0].lower().startswith(weekday.lower()):
            today_session = cells[1]
            break

    # Structured log entries (newest first): parse each "### date — session"
    # block's table rows into {exercise, load_kg, reps[], note}.
    log_section = _section(log, "Log")
    blocks = [e.strip() for e in re.split(r"\n(?=### )", log_section)
              if e.strip().startswith("### ")]
    entries = []
    for block in blocks[:20]:
        head = block.split("\n", 1)[0][4:].strip()
        hm = re.match(r"(\d{4}-\d{2}-\d{2})\s*[—-]\s*(.*)", head)
        date, session = (hm.group(1), hm.group(2).strip()) if hm else ("", head)
        rows = []
        for line in block.split("\n")[1:]:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 3 or not cells[0] or cells[0].lower() in ("exercise",):
                continue
            if set(cells[0]) <= {"-", " ", ":"}:
                continue  # separator row
            lm = re.search(r"(\d+(?:\.\d+)?)", cells[1])
            reps = [int(x) for x in re.findall(r"\d+", cells[2])]
            rows.append({
                "exercise": cells[0],
                "load":     cells[1],
                "load_kg":  float(lm.group(1)) if lm else None,
                "reps":     reps,
                "note":     " ".join(cells[3:]).strip(),
            })
        if rows:
            entries.append({"date": date, "session": session, "rows": rows})

    # Diet targets: calories / protein / fat from the Daily Targets table.
    diet_section = _section(diet, "Daily Targets")
    def _target(name):
        m = re.search(rf"\|\s*{name}\s*\|\s*([\d,\.]+)", diet_section, re.IGNORECASE)
        return float(m.group(1).replace(",", "")) if m else None
    diet_targets = {
        "calories":  _target("Calories"),
        "protein_g": _target("Protein"),
        "fat_g":     _target("Fat"),
    }
    # Non-table prose in the section (rationale / bodyweight check)
    diet_notes = "\n".join(l for l in diet_section.split("\n")
                           if not l.strip().startswith("|")).strip()

    return {
        "today": weekday,
        "today_session": today_session,
        "program_header_md": program.split("\n## ", 1)[0].strip(),
        "schedule_md": _section(program, "Weekly Schedule"),
        "structure_md": _section(program, "Set and Rest"),
        "log_entries": entries,
        "diet_targets": diet_targets,
        "diet_notes_md": diet_notes,
    }


class GymSetIn(BaseModel):
    exercise: str
    load: str        # free text: "60kg", "BW", …
    reps: str        # free text: "8, 8, 7"
    note: Optional[str] = ""

class GymLogIn(BaseModel):
    session: str               # e.g. "Day A — Lower (Quad + Glute)"
    date: Optional[str] = None # YYYY-MM-DD, default today
    sets: List[GymSetIn]


@router.post("/api/life/gym/log", status_code=201)
def add_gym_log(body: GymLogIn):
    if not body.sets:
        raise HTTPException(status_code=400, detail="Log at least one exercise.")
    day = body.date or dt_date.today().isoformat()

    block = [f"### {day} — {body.session.strip()}", "",
             "| Exercise | Load | Reps | Notes |", "|---|---|---|---|"]
    for s in body.sets:
        if not s.exercise.strip():
            continue
        block.append(f"| {s.exercise.strip()} | {s.load.strip()} | {s.reps.strip()} "
                     f"| {(s.note or '').strip()} |")
    block_text = "\n".join(block)

    p = _vault_path(GYM_LOG_MD)
    content = p.read_text(errors="replace")
    marker = "<!-- Add sessions below. Most recent at top. -->"
    if marker in content:
        content = content.replace(marker, marker + "\n\n" + block_text, 1)
    else:
        content = content.rstrip("\n") + "\n\n" + block_text + "\n"
    p.write_text(content)
    return {"date": day, "exercises": len(body.sets)}

