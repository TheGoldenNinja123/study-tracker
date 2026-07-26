"""Shared quiz-generation helpers used by focus, notebook, mistakes, and
integration quiz routers, plus PDF/image content-block building used by
minor-topic extraction and planner uploads."""

import base64
import json
import re

from typing import Optional

import anthropic
from fastapi import HTTPException
from pydantic import BaseModel


class QuizAnswerIn(BaseModel):
    """A single answered quiz question, as submitted by the frontend.
    Shared by notebook-quiz and mistakes-quiz submission routes."""
    text: str
    option_a: str
    option_b: str
    option_c: str
    option_d: str
    correct_answer: str
    user_answer: str
    explanation: str
    bloom_level: str
    minor_topic: Optional[str] = None
    minor_topic_id: Optional[int] = None   # resolved at generation time (authoritative)

# ── File content blocks (PDF/image → Claude content block) ──────────────────

_MEDIA_TYPE_MAP = {
    "pdf":  "application/pdf",
    "png":  "image/png",
    "jpg":  "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif":  "image/gif",
}

def _file_content_block(file_bytes: bytes, filename: str) -> dict:
    """Return the correct Claude content block for a PDF or image file."""
    ext = (filename or "").rsplit(".", 1)[-1].lower()
    media_type = _MEDIA_TYPE_MAP.get(ext, "application/pdf")
    data = base64.standard_b64encode(file_bytes).decode("utf-8")
    if media_type == "application/pdf":
        return {"type": "document", "source": {"type": "base64",
                "media_type": "application/pdf", "data": data}}
    return {"type": "image", "source": {"type": "base64",
            "media_type": media_type, "data": data}}


# ── Topic-filtered source text ───────────────────────────────────────────────

def _filter_text_to_topics(text: str, topic_names: list, pdf_name: str = "") -> str:
    """Extract only the sections whose heading exactly matches a session topic name.

    Splits the PDF text at every heading line, then keeps only the sections
    where the heading matches one of the session topic names. Everything under
    a non-matching heading is discarded entirely.

    A heading is:
      - a markdown heading (line starts with one or more #), OR
      - a standalone short line (≤ 80 chars) that appears as its own paragraph
        (preceded and followed by a blank line, or at the start/end of text),
        does not end in sentence-terminal punctuation (.!?,:;), contains at
        least one letter, and is not a list item, figure label, or URL.

    Matching is case-insensitive with punctuation stripped. An exact full-string
    match is required (after normalisation) — substring containment is only
    allowed when one string is a clean subset of the other with no extra words.

    Pre-heading content (before the first detected heading) is always discarded.
    """
    if not text or not topic_names:
        return text or ""

    def _norm(s: str) -> str:
        return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()

    norm_topics = [_norm(t) for t in topic_names]

    lines = text.split("\n")

    def _is_heading(i: int) -> bool:
        s = lines[i].strip()
        if not s:
            return False
        # Markdown heading — always a heading regardless of context
        if s.startswith("#"):
            return True
        # For non-markdown: must be short, not end in terminal punctuation,
        # not be a list/figure/URL, and be surrounded by blank lines (paragraph-isolated)
        if len(s) > 80:
            return False
        if s[-1] in ".!?,:;)":
            return False
        if not any(c.isalpha() for c in s):
            return False
        if s.startswith(("-", "*", "•", "[", "http")):
            return False
        if s[0].isdigit() and "." in s[:4]:  # "1. Item" list style
            return False
        # Require blank line before (or start of text) AND blank line after (or end)
        prev_blank = (i == 0) or (lines[i - 1].strip() == "")
        next_blank = (i == len(lines) - 1) or (lines[i + 1].strip() == "")
        return prev_blank and next_blank

    def _heading_text(line: str) -> str:
        return re.sub(r"^#+\s*", "", line.strip())

    def _matches_topic(heading: str) -> bool:
        nh = _norm(heading)
        if not nh:
            return False
        for nt in norm_topics:
            if not nt:
                continue
            if nt == nh:
                return True
            nh_stripped = re.sub(r"^(the|a|an) ", "", nh).strip()
            nt_stripped = re.sub(r"^(the|a|an) ", "", nt).strip()
            if nt_stripped == nh_stripped:
                return True
            # Subset match: all significant words (>3 chars) in the heading appear in the
            # topic name, or vice versa. Handles "Semilunar Valves" (PDF heading) matching
            # topic "Operation of Semilunar Valves".
            nh_words = {w for w in nh_stripped.split() if len(w) > 3}
            nt_words = {w for w in nt_stripped.split() if len(w) > 3}
            if nh_words and nt_words:
                if nh_words.issubset(nt_words) or nt_words.issubset(nh_words):
                    return True
        return False

    # Split text into sections: (heading_line or None, body_lines[])
    sections: list[tuple[str | None, list[str]]] = []
    current_heading: str | None = None
    current_body: list[str] = []

    for i, line in enumerate(lines):
        if _is_heading(i):
            # Save previous section only if it has a heading (discard pre-heading preamble)
            if current_heading is not None:
                sections.append((current_heading, current_body))
            current_heading = line
            current_body = []
        else:
            current_body.append(line)

    # Save last section
    if current_heading is not None:
        sections.append((current_heading, current_body))

    # Pass 1: keep sections whose heading matches a session topic, absorbing any
    # immediately following sub-sections that don't match another session topic.
    # This handles PDFs where a matched heading like "Operation of Semilunar Valves"
    # is immediately followed by sub-headings like "Valves open" / "Valves close"
    # whose body lines contain the actual content — without this, those sub-sections
    # are discarded and the matched section ends up with an empty body.
    kept: list[str] = []
    i = 0
    while i < len(sections):
        heading_line, body_lines = sections[i]
        heading_text = _heading_text(heading_line)
        if not _matches_topic(heading_text):
            i += 1
            continue
        # Absorb following non-matching sub-sections until the next session-topic heading
        combined_body = list(body_lines)
        j = i + 1
        while j < len(sections):
            next_heading_line, next_body_lines = sections[j]
            next_heading_text = _heading_text(next_heading_line)
            if _matches_topic(next_heading_text):
                break  # next session-topic section — stop absorbing
            combined_body.append(next_heading_line)
            combined_body.extend(next_body_lines)
            j += 1
        section = (heading_line + "\n" + "\n".join(combined_body)).strip()
        if section:
            kept.append(section)
        i = j  # skip the absorbed sub-sections

    if kept:
        return "\n\n".join(kept)

    # Pass 2 (fallback): heading didn't match, but the section BODY mentions the
    # topic. This handles PDFs where topics are grouped under a broader heading
    # (e.g. Cecum / Transverse Colon described together under "Large Intestine").
    # Build keyword sets (>3 chars) from each topic name, excluding generic filler words.
    _FILLER = {"with", "from", "that", "this", "into", "have", "been", "their",
               "they", "what", "when", "where", "which", "will", "your", "about"}
    topic_keywords: list[set] = []
    for nt in norm_topics:
        kws = {w for w in nt.split() if len(w) > 3 and w not in _FILLER}
        if kws:
            topic_keywords.append(kws)

    for heading_line, body_lines in sections:
        body_lower = " ".join(body_lines).lower()
        # Include this section if ANY topic has ≥ 2/3 of its keywords in the body
        def _kw_match(kws):
            if not kws:
                return False
            hits = sum(1 for kw in kws if kw in body_lower)
            return hits >= max(1, len(kws) * 2 // 3)
        if any(_kw_match(kws) for kws in topic_keywords):
            section = (heading_line + "\n" + "\n".join(body_lines)).strip()
            if section:
                kept.append(section)

    return "\n\n".join(kept)


# ── Quiz generation helpers ───────────────────────────────────────────────────

def _build_style_context(past_examples: list, n: int = 20) -> str:
    """Build a strong past-paper style instruction block from extracted examples."""
    if not past_examples:
        return ""
    ex_lines = []
    for i, ex in enumerate(past_examples[:n], 1):
        q    = ex.get("text", "").strip()
        a    = ex.get("option_a", "").strip()
        b    = ex.get("option_b", "").strip()
        c    = ex.get("option_c", "").strip()
        d    = ex.get("option_d", "").strip()
        ans  = ex.get("correct_answer", "").strip().upper()
        ex_lines.append(
            f"{i}. {q}\n"
            f"   A) {a}\n"
            f"   B) {b}\n"
            f"   C) {c}\n"
            f"   D) {d}\n"
            f"   Correct: {ans}"
        )
    ex_text = "\n\n".join(ex_lines)
    return (
        "\n\n=== PAST EXAM QUESTIONS — MIRROR THIS STYLE EXACTLY ===\n"
        "The questions below are real questions from this student's past exams.\n"
        "Your generated questions MUST be indistinguishable in style, covering:\n"
        "  • Stem length and phrasing — match the directness and specificity\n"
        "  • Difficulty — same level of detail tested\n"
        "  • Distractors — wrong options must be plausible, same category as correct answer\n"
        "  • Tone — do NOT add clinical scenarios unless the examples below use them\n"
        "  • Answer distribution — spread correct answers across A/B/C/D\n\n"
        f"{ex_text}\n"
        "=== END OF STYLE EXAMPLES ===\n"
    )


def _quiz_format_prompt(question_format: str, n: int) -> str:
    """Return the JSON schema block and rules for the requested question format."""
    # mcq only
    return f"""Generate as many multiple-choice questions as the content supports (up to {n}).
If the content is limited, generate fewer — do NOT omit questions just because you cannot reach {n}.

Return ONLY a JSON array. Each element:
{{
  "text": "Question stem",
  "option_a": "Option A text",
  "option_b": "Option B text",
  "option_c": "Option C text",
  "option_d": "Option D text",
  "correct_answer": "A",
  "explanation": "Brief explanation of why the answer is correct",
  "bloom_level": "recall",
  "minor_topic": "name of the minor topic this tests",
  "source_quote": "copy the exact sentence or phrase from the SESSION CONTENT that justifies this question"
}}

Rules:
- correct_answer must be exactly one of: A, B, C, D
- bloom_level must be exactly one of: recall, application, integration
- Vary difficulty and bloom levels across the question set
- Make distractors plausible but clearly wrong
- minor_topic should match a topic from the source content
- source_quote MUST be a verbatim excerpt from the SESSION CONTENT — if you cannot find one, omit the source_quote field but still include the question"""


def _bloom_type_instruction(bloom_type: str) -> str:
    """Return an instruction fragment constraining the Bloom level of generated questions."""
    if bloom_type == "recall":
        return "\nQUESTION TYPE: ALL questions must be RECALL level — definitions, mechanisms, key facts, and direct knowledge. No clinical scenarios."
    if bloom_type == "application":
        return "\nQUESTION TYPE: ALL questions must be APPLICATION level — clinical or practical scenarios where the student applies knowledge to a new situation."
    return ""   # mixed / split handled by caller


# ── Question-repeat de-duplication (shared by focus-quiz and notebook-quiz) ──────
# A question is a near-duplicate of another when their content-word sets overlap
# heavily (Jaccard ≥ threshold). Used to guarantee questions already answered
# correctly are never served again — the core of weakness-targeting.
_QUIZ_STOPWORDS = {
    "a","an","the","is","are","was","were","be","been","being","have","has",
    "had","do","does","did","will","would","could","should","may","might",
    "what","which","who","how","why","when","where","in","on","at","to",
    "of","for","and","or","but","not","with","from","this","that","these",
    "those","its","their","they","it","he","she","we","you","i","as","by",
    "if","so","than","then","into","about","through","each","most","all",
    "one","two","three","four","five","some","any","each","between","among",
    "can","cannot","both","only","also","just","more","other","following",
}
# Only drop near-identical wording. (0.65 was too aggressive — killed valid questions.)
_QUIZ_DEDUP_THRESHOLD = 0.72


# ── Mastery model ────────────────────────────────────────────────────────────
# A topic isn't "mastered/strong" until it has been tested enough times — a 100%
# score from a single question is unproven, so it keeps getting quizzed.
_MASTERY_MIN_QUESTIONS     = 10
_MASTERY_MIN_ACCURACY      = 70   # below this = "weak"; at/above = building/strong/mastered
_MASTERY_MASTERED_ACCURACY = 85   # at/above this over >=10 questions = "mastered"

def _topic_tier(question_count, accuracy) -> str:
    """Strength tier under the 10-question mastery rule:
      untested  — never quizzed (0 questions)
      weak      — below 70% (always needs work, however many questions)
      building  — >=70% but fewer than 10 questions (looks good but unproven)
      strong    — >=70% (but <85%) over >=10 questions
      mastered  — >=85% over >=10 questions
    Quiz targets = untested + weak + building. Retired = strong + mastered."""
    qc = question_count or 0
    if qc == 0:
        return "untested"
    if accuracy is None or accuracy < _MASTERY_MIN_ACCURACY:
        return "weak"
    if qc < _MASTERY_MIN_QUESTIONS:
        return "building"
    return "mastered" if accuracy >= _MASTERY_MASTERED_ACCURACY else "strong"

def _tier_is_target(tier: str, due: bool = False) -> bool:
    """Quiz targets: untested/weak/building, plus any topic due for spaced-rep
    review — a due strong/mastered topic re-enters the pool until it passes."""
    return due or tier in ("untested", "weak", "building")


def _focus_priority_rank(tier: str, question_count, due: bool = False) -> int:
    """Session-focus targeting order (lower = higher priority). Both weak buckets lead
    (your actual <70% weak areas), barely-tested first so new weak ground surfaces early;
    due reviews outrank building — a decaying strong topic is more urgent than an
    unproven one you saw recently:
      0  weak     & <10 questions   (failing AND barely tested — drill first)
      1  weak     & >=10 questions  (confirmed, persistent weakness)
      2  due review (strong/mastered past its next_due date)
      3  building (>=70%, <10 questions — looks good but unproven)
      4  strong   (70-85% over >=10 questions)
      5  mastered (>=85% over >=10 questions)"""
    if tier == "weak":
        return 0 if (question_count or 0) < _MASTERY_MIN_QUESTIONS else 1
    if due and tier in ("strong", "mastered"):
        return 2
    return {"building": 3, "strong": 4, "mastered": 5}.get(tier, 9)


def _spread_weighted(items: list, budget: int, alloc: dict) -> None:
    """Add `budget` questions across (name, weight) items by weight (largest-remainder),
    accumulating into `alloc`. Never exceeds the budget."""
    if not items or budget <= 0:
        return
    tw = sum(w for _, w in items)
    raw = [(n, w / tw * budget) for n, w in items]
    used = 0
    for n, x in raw:
        g = int(x)
        alloc[n] = alloc.get(n, 0) + g
        used += g
    for n, x in sorted(raw, key=lambda t: t[1] - int(t[1]), reverse=True):
        if used >= budget:
            break
        alloc[n] = alloc.get(n, 0) + 1
        used += 1


def _allocate_quiz_questions(weak_with_acc: list, untested: list, building: list,
                             due: list = None, total: int = 20,
                             due_share: float = 0.25) -> list:
    """Phased allocation of `total` questions:
      1. UNTESTED — coverage priority: 1 question each so no topic lingers untested.
         Capped at 60% of the quiz when there's depth work to do, so each round still
         drills weaknesses; uncovered untested topics clear over the next round(s).
      2. WEAK — severity-weighted drilling (weight 80-accuracy; closest to 0% most).
      3. DUE — spaced-rep reviews (previously mastered, past next_due; ordered most
         overdue first). 2 questions each — a 1-question review can't be graded —
         capped at `due_share` of the quiz (25% default, boosted near exams) so a
         review backlog drains gradually.
      4. BUILDING — flat, keeps pushing not-yet-proven topics toward the 10-question bar.
    Returns [(topic, n_questions)] for topics getting >=1, sorted by count desc."""
    due = due or []
    if total <= 0 or not (weak_with_acc or untested or building or due):
        return []
    alloc: dict = {}
    has_depth = bool(weak_with_acc or building or due)
    # Phase 1: untested coverage.
    untested_cap = round(total * 0.6) if has_depth else total
    take = min(len(untested), untested_cap, total)
    for n in untested[:take]:
        alloc[n] = 1
    rem = total - sum(alloc.values())
    # Phase 2: weak drilling (most of the remainder when building/due also compete).
    # Reserve the due phase's share off the top first so a boosted due_share (near
    # an exam) actually reaches reviews instead of being eaten by weak drilling.
    if weak_with_acc and rem > 0:
        if not (building or due):
            weak_budget = rem
        else:
            due_reserve = min(rem, round(total * due_share)) if due else 0
            weak_budget = max(1, round((rem - due_reserve) * 0.75))
        _spread_weighted([(n, max(1.0, 80.0 - a)) for n, a in weak_with_acc], weak_budget, alloc)
        rem = total - sum(alloc.values())
    # Phase 3: due reviews — 2 questions each within the due_share budget
    # (25% normally, boosted near exams); an odd leftover question goes to the
    # first (most overdue) topic instead of starting an ungradeable 1-question review.
    if due and rem > 0:
        due_budget = min(rem, round(total * due_share))
        given = []
        for n in due:
            if due_budget - len(given) * 2 < 2:
                break
            alloc[n] = alloc.get(n, 0) + 2
            given.append(n)
        if given and due_budget - len(given) * 2 == 1:
            alloc[given[0]] += 1
        rem = total - sum(alloc.values())
    # Phase 4: building baseline.
    if building and rem > 0:
        _spread_weighted([(n, 1.0) for n in building], rem, alloc)
        rem = total - sum(alloc.values())
    # Phase 5: any leftover → whatever pool exists (don't waste questions).
    # Due only receives leftovers when it's the ONLY pool (everything else
    # mastered) — otherwise the 25% cap is the backlog throttle.
    if rem > 0:
        pool = ([(n, max(1.0, 80.0 - a)) for n, a in weak_with_acc]
                or [(n, 1.0) for n in building]
                or [(n, 1.0) for n in untested[take:]] or [(n, 1.0) for n in untested]
                or [(n, 1.0) for n in due])
        _spread_weighted(pool, rem, alloc)
    return sorted([(n, c) for n, c in alloc.items() if c >= 1], key=lambda t: -t[1])


def _topics_covered_by_text(topic_names: list, text: str) -> list:
    """Subset of `topic_names` whose name is actually covered by `text` (the
    selected PDF material). A topic counts as covered when a strong majority of
    its distinctive words (len>=4, non-stopword) appear in the text — so an
    'untested' quiz only ever targets topics the chosen PDF really contains."""
    text_tokens = set(re.sub(r"[^a-z0-9 ]", " ", (text or "").lower()).split())
    if not text_tokens:
        return []
    covered = []
    for name in topic_names:
        toks = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower()).split()
        sig = [w for w in toks if len(w) >= 4 and w not in _QUIZ_STOPWORDS]
        # Very short names (e.g. "DNA", "pH") — match on any token instead.
        check = sig or toks
        if not check:
            continue
        present = sum(1 for w in check if w in text_tokens)
        if present >= max(1, round(0.6 * len(check))):
            covered.append(name)
    return covered


def _q_fingerprint(text: str) -> frozenset:
    """Content-word fingerprint of a question for near-duplicate detection."""
    words = re.sub(r"[^a-z0-9 ]", " ", (text or "").lower()).split()
    return frozenset(w for w in words if len(w) >= 4 and w not in _QUIZ_STOPWORDS)


def _jaccard(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _is_repeat(text: str, seen_fps: list) -> bool:
    """True if `text` is a near-duplicate of any fingerprint in seen_fps."""
    fp = _q_fingerprint(text)
    return any(_jaccard(fp, s) >= _QUIZ_DEDUP_THRESHOLD for s in seen_fps)


def _normalise_questions(questions: list, bloom_type: str | None = None) -> list:
    """Validate, normalise, and shuffle MCQ answer positions to eliminate A/B bias."""
    import random
    valid = []
    for q in questions:
        if not isinstance(q, dict):
            continue
        ca = str(q.get("correct_answer", "A")).upper().strip()
        if ca not in ("A", "B", "C", "D"):
            ca = "A"

        bl = str(q.get("bloom_level", "recall")).lower()
        if bloom_type and bloom_type in ("recall", "application", "integration"):
            bl = bloom_type

        opt_a = str(q.get("option_a", "") or "")
        opt_b = str(q.get("option_b", "") or "")
        opt_c = str(q.get("option_c", "") or "")
        opt_d = str(q.get("option_d", "") or "")

        # Shuffle option order so correct answer is evenly distributed across A–D
        options = {"A": opt_a, "B": opt_b, "C": opt_c, "D": opt_d}
        correct_text = options[ca]
        letters = ["A", "B", "C", "D"]
        random.shuffle(letters)
        shuffled = {new: options[old] for new, old in zip(["A", "B", "C", "D"], letters)}
        ca = next(new for new, old in zip(["A", "B", "C", "D"], letters)
                  if options[old] == correct_text)
        opt_a, opt_b, opt_c, opt_d = shuffled["A"], shuffled["B"], shuffled["C"], shuffled["D"]

        valid.append({
            "text":           str(q.get("text", "")),
            "option_a":       opt_a,
            "option_b":       opt_b,
            "option_c":       opt_c,
            "option_d":       opt_d,
            "correct_answer": ca,
            "explanation":    str(q.get("explanation", "")),
            "bloom_level":    bl,
            "minor_topic":    q.get("minor_topic"),
            "source_quote":   str(q.get("source_quote", "") or ""),
        })
    return valid


def _salvage_json_objects(text: str) -> list:
    """Extract every complete top-level JSON object from a (possibly truncated)
    array string. Used to recover questions when the model's JSON array is cut
    off mid-stream by the output-token limit.

    Walks the string tracking brace depth (ignoring braces inside strings) and
    parses each balanced {...} object. Incomplete trailing objects are dropped.
    """
    objs: list = []
    depth = 0
    start = None
    in_str = False
    escape = False
    for i, ch in enumerate(text):
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start is not None:
                    chunk = text[start:i + 1]
                    try:
                        objs.append(json.loads(chunk))
                    except json.JSONDecodeError:
                        pass
                    start = None
    return objs


def _run_quiz_generation(prompt: str, max_tokens: int = 8192, system: str = None, n_questions: int = 0) -> list:
    """Call Claude and parse the JSON question array from the response."""
    client = anthropic.Anthropic()
    # Always use Haiku 4.5 — it supports far more output tokens than these quizzes
    # need, so there is no reason to fall back to Sonnet for large batches.
    model = "claude-haiku-4-5-20251001"
    if n_questions > 20:
        max_tokens = max(max_tokens, min(16000, n_questions * 400))
    kwargs: dict = dict(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    if system:
        kwargs["system"] = system
    msg = client.messages.create(**kwargs)
    raw = msg.content[0].text.strip()
    stop_reason = getattr(msg, "stop_reason", None)
    if stop_reason == "max_tokens":
        print(f"[quiz-gen] WARNING: response truncated (stop_reason=max_tokens, {len(raw)} chars) — "
              f"salvaging complete questions")

    # Strip markdown code fences (```json ... ``` or ``` ... ```)
    clean = re.sub(r"^```(?:json)?\s*\n?", "", raw, flags=re.MULTILINE)
    clean = re.sub(r"\n?```\s*$", "", clean, flags=re.MULTILINE).strip()

    try:
        questions = json.loads(clean)
    except json.JSONDecodeError:
        # Try to grab a full [...] array first
        questions = None
        m = re.search(r"\[.*\]", clean, re.DOTALL)
        if m:
            try:
                questions = json.loads(m.group())
            except json.JSONDecodeError:
                questions = None
        # Truncated/malformed array — salvage every complete top-level object
        if questions is None:
            questions = _salvage_json_objects(clean)
        if not questions:
            print(f"[quiz-gen] PARSE FAILED. Raw response (first 1000 chars):\n{raw[:1000]}")
            raise HTTPException(status_code=500, detail="Could not parse quiz questions from AI response.")
    # Unwrap {"questions": [...]} or any dict wrapper the model sometimes returns
    if isinstance(questions, dict):
        # Try known keys first, then any key whose value is a non-empty list
        for key in ("questions", "items", "data", "results"):
            if isinstance(questions.get(key), list) and questions[key]:
                questions = questions[key]
                break
        else:
            for val in questions.values():
                if isinstance(val, list) and val:
                    questions = val
                    break
    if not isinstance(questions, list):
        raise HTTPException(
            status_code=500,
            detail="The AI returned an unexpected response format instead of quiz questions. "
                   "This usually means the source content is too sparse for this day's topics. "
                   "Try uploading more source PDFs or checking that topics are linked to notebooks."
        )
    if not questions:
        raise HTTPException(
            status_code=500,
            detail="The AI returned an empty question list. "
                   "The source content may be too limited for these topics. "
                   "Try uploading more source PDFs to the notebook."
        )
    return questions


def _strip_json_fences(raw: str) -> str:
    """Strip ```json ... ``` or ``` ... ``` fences Claude sometimes adds."""
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```\s*$", "", s)
    return s.strip()


def _parse_question_array(raw: str):
    """Robust parse of a JSON array of MCQs from Claude's response.

    Tolerates code fences, leading prose, and trailing commentary by falling back
    to greedy bracket extraction. Returns (questions, error_or_None).
    """
    stripped = _strip_json_fences(raw)
    try:
        return json.loads(stripped), None
    except Exception:
        m = re.search(r"\[.*\]", stripped, re.DOTALL)
        if m:
            try:
                return json.loads(m.group()), None
            except Exception as e2:
                return [], f"JSON parse failed after bracket recovery: {e2}. Raw (first 500): {raw[:500]}"
        return [], f"No JSON array found in response. Raw (first 500): {raw[:500]}"
