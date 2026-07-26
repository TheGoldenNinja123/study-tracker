"""Cross-topic integration quizzes: combine multiple notebook sources from
different topics and generate questions that require knowledge spanning them."""

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import database as db
from routers.quiz.shared import (
    _build_style_context,
    _normalise_questions,
    _quiz_format_prompt,
    _run_quiz_generation,
)

router = APIRouter()


class IntegrationQuizIn(BaseModel):
    source_ids: list[int]
    n_questions: int = 10
    question_format: str = "mcq"
    unit_id: Optional[int] = None


@router.post("/api/notebooks/integration-quiz")
def generate_integration_quiz(body: IntegrationQuizIn):
    if not body.source_ids:
        raise HTTPException(status_code=400, detail="Select at least two sources from different topics.")

    # Filter sources to only those belonging to the specified unit's notebooks
    conn = db.get_conn()
    sources = []
    for sid in body.source_ids:
        row = conn.execute("SELECT * FROM notebook_sources WHERE id = ?", (sid,)).fetchone()
        if not row or not row["extracted_text"]:
            continue
        if body.unit_id:
            nb_row = conn.execute(
                "SELECT unit_id FROM notebooks WHERE id = ?", (row["notebook_id"],)
            ).fetchone()
            if nb_row and nb_row["unit_id"] != body.unit_id:
                continue  # skip sources from other units
        sources.append(dict(row))
    conn.close()

    if len(sources) < 1:
        raise HTTPException(status_code=400, detail="No extracted text available for the selected sources.")

    combined_text = "\n\n---\n\n".join(
        f"[Source: {s['title'] or s['filename'] or 'PDF'}]\n{s['extracted_text']}"
        for s in sources
    )

    # Determine the unit scope for style examples
    scope_unit_id = body.unit_id
    if not scope_unit_id:
        conn = db.get_conn()
        unit_ids = set()
        for s in sources:
            row = conn.execute(
                "SELECT n.unit_id FROM notebooks n WHERE n.id = ?", (s["notebook_id"],)
            ).fetchone()
            if row and row["unit_id"]:
                unit_ids.add(row["unit_id"])
        conn.close()
        scope_unit_id = next(iter(unit_ids)) if len(unit_ids) == 1 else None

    # Find or create an "Integration Quizzes" notebook for the unit so results can be saved
    integration_notebook_id = None
    if scope_unit_id:
        conn = db.get_conn()
        nb_row = conn.execute(
            "SELECT id FROM notebooks WHERE unit_id = ? AND name = 'Integration Quizzes'",
            (scope_unit_id,)
        ).fetchone()
        if nb_row:
            integration_notebook_id = nb_row["id"]
        else:
            cur = conn.execute(
                "INSERT INTO notebooks (name, description, unit_id) VALUES (?, ?, ?)",
                ("Integration Quizzes", "Auto-generated cross-topic integration quiz sessions", scope_unit_id)
            )
            conn.commit()
            integration_notebook_id = cur.lastrowid
        conn.close()

    past_examples = db.get_past_paper_examples(unit_id=scope_unit_id)
    style_context = _build_style_context(past_examples)

    all_minor_topics = db.get_all_minor_topics()
    mt_names = list({mt["name"] for mt in all_minor_topics})
    mt_context = ""
    if mt_names:
        mt_context = "\n\nKnown minor topics:\n" + "\n".join(f"- {n}" for n in mt_names[:60])

    # Format block — integration quizzes are ALWAYS bloom_level=integration
    fmt_block = _quiz_format_prompt(body.question_format, body.n_questions)

    integration_req = (
        "\n\nINTEGRATION requirement: Every question MUST require knowledge from at least TWO different source topics. "
        "Questions should test how concepts from different systems interact, clinical consequences spanning multiple topics, "
        "and comparative reasoning across topics."
    )

    prompt = (
        f"Using ALL the study material below (from MULTIPLE different topics), "
        f"{fmt_block}{integration_req}{style_context}{mt_context}\n\n"
        f"IMPORTANT: bloom_level for every question must be 'integration'.\n\n"
        f"Study material:\n{combined_text}"
    )

    raw_qs = _run_quiz_generation(prompt, max_tokens=8000)
    questions = _normalise_questions(raw_qs, "integration")
    return {"questions": questions, "notebook_id": integration_notebook_id}
