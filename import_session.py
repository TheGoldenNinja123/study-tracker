"""
import_session.py — Parse a Study Tracker Update Block and write confidence ratings.

Usage:
    python import_session.py "<update block>"   # paste block as a string argument
    cat update.txt | python import_session.py   # or pipe from stdin
"""

import difflib
import re
import sys

import database as db

FUZZY_THRESHOLD = 0.80  # minimum similarity ratio to accept a match


def read_block() -> str:
    if len(sys.argv) > 1:
        return sys.argv[1]
    if not sys.stdin.isatty():
        return sys.stdin.read()
    print("Usage: python import_session.py \"<update block>\"")
    print("       cat update.txt | python import_session.py")
    sys.exit(1)


def parse_block(text: str) -> dict:
    """
    Extract session date, macro-topic ratings, and micro-topic ratings.

    The block contains two explicit rating sections detected by header keywords:
      Macro section header:  "Confidence ratings (post-session):"
      Micro section header:  any line containing "micro" and "confidence"

    Within the macro section each row is:
        - Name: Mechanism X/5, Structure X/5
    Within the micro section each row is:
        - Name (Parent name): Mechanism X/5, Structure X/5
    """
    if "--- STUDY TRACKER UPDATE ---" not in text:
        print("ERROR: Input does not look like a Study Tracker Update Block.")
        print("Expected to find '--- STUDY TRACKER UPDATE ---'")
        sys.exit(1)

    date_match   = re.search(r"Session date:\s*(.+)", text)
    session_date = date_match.group(1).strip() if date_match else None

    # Pattern for a rating line in the macro section (optional leading dash)
    _macro_line = re.compile(
        r"^-?\s*(.+?):\s+Mechanism\s+(\d+(?:\.\d+)?)/5,?\s+Structure\s+(\d+(?:\.\d+)?)/5",
        re.IGNORECASE,
    )
    # Pattern for a rating line in the micro section (parent in parentheses before colon)
    _micro_line = re.compile(
        r"^-?\s*(.+?)\s+\(([^)]+)\):\s+Mechanism\s+(\d+(?:\.\d+)?)/5,?\s+Structure\s+(\d+(?:\.\d+)?)/5",
        re.IGNORECASE,
    )

    macro_ratings = []
    micro_ratings = []
    section = None  # "macro" | "micro" | None

    for raw_line in text.splitlines():
        line = raw_line.strip()

        # ── Section header detection ──────────────────────────────────────────
        if re.search(
            r"confidence ratings?\s*\(post.?session\)|macro.?topic ratings?",
            line, re.IGNORECASE
        ):
            section = "macro"
            continue
        if re.search(
            r"micro.?topic.+confidence|confidence.+micro.?topic|micro.?topic ratings?",
            line, re.IGNORECASE
        ):
            section = "micro"
            continue
        # Non-indented non-dash lines with ":" reset the section,
        # unless they are rating lines (which contain "Mechanism X/5")
        if (line and not line.startswith("-") and section and ":" in line
                and not re.search(r"mechanism\s+[\d.]+/5", line, re.IGNORECASE)):
            section = None

        # ── Parse rating line according to current section ────────────────────
        if section == "macro":
            m = _macro_line.match(line)
            if m:
                macro_ratings.append({
                    "name":      m.group(1).strip(),
                    "mechanism": float(m.group(2)),
                    "structure": float(m.group(3)),
                })

        elif section == "micro":
            m = _micro_line.match(line)
            if m:
                micro_ratings.append({
                    "name":      m.group(1).strip(),
                    "parent":    m.group(2).strip(),
                    "mechanism": float(m.group(3)),
                    "structure": float(m.group(4)),
                })

    return {
        "session_date":  session_date,
        "macro_ratings": macro_ratings,
        "micro_ratings": micro_ratings,
    }


# ── Matching helpers ──────────────────────────────────────────────────────────

def _normalise(s: str) -> str:
    return re.sub(r"[\s\-\–\—]+", " ", s).strip().lower()


def _fuzzy_match(name: str, candidates: list, name_key: str) -> tuple:
    """
    Three-pass match of `name` against `candidates` (list of dicts).
    Returns (matched_dict, match_type) or (None, "").
    """
    # Pass 1 — exact
    for c in candidates:
        if c[name_key] == name:
            return c, "exact"

    # Pass 2 — case-insensitive
    name_lower = name.lower()
    for c in candidates:
        if c[name_key].lower() == name_lower:
            return c, "case-insensitive"

    # Pass 3 — fuzzy
    name_norm  = _normalise(name)
    norm_names = [_normalise(c[name_key]) for c in candidates]
    close = difflib.get_close_matches(name_norm, norm_names, n=1, cutoff=FUZZY_THRESHOLD)
    if close:
        idx   = norm_names.index(close[0])
        ratio = difflib.SequenceMatcher(None, name_norm, close[0]).ratio()
        return candidates[idx], f"fuzzy ({ratio:.0%})"

    return None, ""


def match_outcome(name: str, all_outcomes: list) -> tuple:
    return _fuzzy_match(name, all_outcomes, "name")


def match_minor_topic(name: str, parent: str, all_minor_topics: list) -> tuple:
    """Match a micro-topic name, narrowing the candidate pool by parent outcome first."""
    parent_norm = _normalise(parent)
    narrowed = [
        mt for mt in all_minor_topics
        if _normalise(mt["outcome_name"]) == parent_norm
    ]
    # Fall back to full list if the parent name didn't narrow anything
    candidates = narrowed if narrowed else all_minor_topics
    return _fuzzy_match(name, candidates, "name")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    db.init_db()

    text   = read_block()
    parsed = parse_block(text)

    if parsed["session_date"]:
        print(f"Session date: {parsed['session_date']}")

    macro = parsed["macro_ratings"]
    micro = parsed["micro_ratings"]

    if not macro and not micro:
        print("No confidence ratings found in block.")
        sys.exit(0)

    print(f"Found {len(macro)} macro-topic rating(s) and {len(micro)} micro-topic rating(s) to import.\n")

    all_outcomes     = db.get_all_outcomes()
    all_minor_topics = db.get_all_minor_topics()

    # ── Macro-topic ratings → confidence_ratings ──────────────────────────────
    macro_to_save = []
    if macro:
        print("── Macro-topic ratings ─────────────────────────────────────")
        for r in macro:
            outcome, match_type = match_outcome(r["name"], all_outcomes)
            if outcome:
                macro_to_save.append({
                    "outcome_id": outcome["id"],
                    "phase":      "after",
                    "mechanism":  round(r["mechanism"]),
                    "structure":  round(r["structure"]),
                })
                print(f"  ✓ {r['name'][:72]}")
                print(f"    → outcome id {outcome['id']} | match: {match_type} "
                      f"| Mechanism {r['mechanism']}/5, Structure {r['structure']}/5")
            else:
                print(f"  ✗ WARNING: No match for \"{r['name']}\"")
                print(f"    Skipping — check the outcome name in the Setup tab.")

    # ── Micro-topic ratings → minor_topic_ratings ─────────────────────────────
    micro_to_save = []
    if micro:
        print("\n── Micro-topic ratings ─────────────────────────────────────")
        for r in micro:
            mt, match_type = match_minor_topic(r["name"], r["parent"], all_minor_topics)
            if mt:
                micro_to_save.append({
                    "minor_topic_id": mt["id"],
                    "phase":          "after",
                    "mechanism":      round(r["mechanism"]),
                    "structure":      round(r["structure"]),
                })
                print(f"  ✓ {r['name'][:60]} (parent: {r['parent'][:40]})")
                print(f"    → minor_topic id {mt['id']} | match: {match_type} "
                      f"| Mechanism {r['mechanism']}/5, Structure {r['structure']}/5")
            else:
                print(f"  ✗ WARNING: No match for \"{r['name']}\" (parent: \"{r['parent']}\")")
                print(f"    Skipping — check the minor topic name in Setup.")

    # ── Persist ───────────────────────────────────────────────────────────────
    if macro_to_save:
        db.save_ratings(macro_to_save)
        print(f"\nSaved {len(macro_to_save)} macro-topic rating(s) to confidence_ratings.")

    if micro_to_save:
        db.save_minor_topic_ratings(micro_to_save)
        print(f"Saved {len(micro_to_save)} micro-topic rating(s) to minor_topic_ratings.")

    if not macro_to_save and not micro_to_save:
        print("\nNothing saved — no outcomes or minor topics could be matched.")


if __name__ == "__main__":
    main()
