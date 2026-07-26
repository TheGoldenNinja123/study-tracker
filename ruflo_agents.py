"""
ruflo_agents.py
───────────────
Higher-level agent workflows built on ruflo_client.py.
"""

import json
import logging
import re
from typing import Any, Optional

import anthropic
import database as db
import ruflo_client as rc

logger = logging.getLogger(__name__)
_claude = anthropic.Anthropic()


def _ruflo_up() -> bool:
    return rc.is_ruflo_available()


def enhance_focus_prompt_with_rag(
    base_prompt: str,
    unit_id: int,
    weak_outcome_names: list[str],
) -> str:
    """Inject RAG lecture excerpts and struggle patterns into a focus prompt."""
    query = " ".join(weak_outcome_names[:6])
    rag_hits = rc.rag_retrieve(query, unit_id=unit_id, limit=5)
    struggle_hits = rc.memory_search(
        f"struggle unit {unit_id}", namespace="study-patterns", limit=3
    )

    if not rag_hits and not struggle_hits:
        return base_prompt

    sep = "─" * 52
    extra_lines = []

    if rag_hits:
        extra_lines += ["", sep, "SOURCE MATERIAL EXCERPTS (from your lecture notes)", sep, ""]
        for hit in rag_hits:
            text = hit["text"][:400] + ("…" if len(hit["text"]) > 400 else "")
            extra_lines.append(f"  [{hit['heading']}]")
            extra_lines.append(f"  {text}")
            extra_lines.append("")

    if struggle_hits:
        extra_lines += [sep, "YOUR PAST STRUGGLE PATTERNS", sep, ""]
        for s in struggle_hits:
            extra_lines.append(f"  {s.get('value', '')}")
        extra_lines.append("")

    return base_prompt + "\n" + "\n".join(extra_lines)


def analyse_and_store_session_patterns(
    session_id: int,
    unit_id: int,
    wrong_questions: list[dict],
) -> dict:
    """Analyse wrong answers and store misconception patterns in memory."""
    if not wrong_questions:
        return {"stored": False}

    items_text = "\n".join(
        f"- {q.get('text', '')} (correct: {q.get('correct_answer')}, "
        f"student: {q.get('user_answer')}, "
        f"topic: {q.get('minor_topic_name', 'unknown')})"
        for q in wrong_questions[:15]
    )

    msg = _claude.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=512,
        messages=[{"role": "user", "content": (
            "Analyse these wrong quiz answers and identify 2-3 specific misconception patterns. "
            "Name the concept confused, not just the topic. "
            "Return JSON only: {\"patterns\": [{\"concept\": str, \"misconception\": str}]}\n\n"
            f"{items_text}"
        )}],
    )

    patterns = _extract_json(msg.content[0].text) or {}
    if not patterns.get("patterns"):
        return {"stored": False}

    summary = "; ".join(
        f"{p['concept']}: {p['misconception']}"
        for p in patterns["patterns"]
    )
    rc.memory_store(
        key=f"session:{session_id}:patterns",
        content=f"Session {session_id} (unit {unit_id}): {summary}",
        namespace="study-patterns",
        metadata={"unit_id": unit_id, "session_id": session_id},
    )
    return {"stored": True, "patterns": patterns["patterns"]}


def ingest_pdf_to_rag(
    pdf_text: str,
    headings: list[str],
    unit_id: int,
    source_pdf: str,
    outcome_id: Optional[int] = None,
) -> dict:
    """Chunk PDF text by headings and store in RAG vector store."""
    if not pdf_text:
        return {"chunks_stored": 0}

    chunks = _chunk_by_headings(pdf_text, headings)
    stored = rc.rag_ingest_chunks(
        chunks=[
            {"text": c["text"], "heading": c["heading"], "outcome_id": outcome_id}
            for c in chunks
        ],
        unit_id=unit_id,
        source_pdf=source_pdf,
    )
    rc.cost_record("rag_ingest", "embedding", len(pdf_text), 0)
    return {"chunks_stored": stored}


def _chunk_by_headings(text: str, headings: list[str]) -> list[dict]:
    if not headings:
        return [{"heading": "Full document", "text": text[:3000]}]
    chunks = []
    remaining = text
    for i, heading in enumerate(headings):
        idx = remaining.lower().find(heading.lower())
        if idx == -1:
            continue
        next_heading = headings[i + 1] if i + 1 < len(headings) else None
        end_idx = len(remaining)
        if next_heading:
            ni = remaining.lower().find(next_heading.lower(), idx + 1)
            if ni != -1:
                end_idx = ni
        chunk_text = remaining[idx:end_idx].strip()
        if len(chunk_text) > 50:
            chunks.append({"heading": heading, "text": chunk_text[:2000]})
    return chunks or [{"heading": "Full document", "text": text[:3000]}]


def create_study_plan(
    unit_id: int,
    goal_description: str,
    deadline_days: int,
    weak_outcomes: list[dict],
) -> dict:
    """Generate a day-by-day study plan using Claude."""
    context = "\n".join(
        f"- {o['name']} (accuracy: {o.get('accuracy', 'untested')}, priority: {o.get('priority')})"
        for o in weak_outcomes[:10]
    )
    msg = _claude.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1500,
        messages=[{"role": "user", "content": (
            f"Create a {deadline_days}-day study plan for this goal: {goal_description}\n\n"
            f"Weak outcomes to address:\n{context}\n\n"
            "Return JSON: {\"plan\": [{\"day\": int, \"focus\": str, \"outcomes\": [str], \"actions\": [str]}]}"
        )}],
    )
    plan = _extract_json(msg.content[0].text) or {}
    return {"goal_id": None, "plan": plan.get("plan", []), "source": "claude"}


def _extract_json(raw: Any) -> Any:
    if isinstance(raw, (list, dict)):
        return raw
    text = str(raw)
    text = re.sub(r"```(?:json)?", "", text).strip().rstrip("`").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"[\[\{].*[\]\}]", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except Exception:
                pass
    return None


def _ts() -> str:
    import time
    return str(int(time.time()))