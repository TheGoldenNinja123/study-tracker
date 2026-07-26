"""
import_quiz.py  —  Scrape a completed NotebookLM quiz and import results.

Usage:
    python import_quiz.py <notebooklm_quiz_url>

First run opens a browser window so you can log in to Google.
Auth is saved to auth_state.json so subsequent runs are fully automatic.
"""

import asyncio
import base64
import json
import os
import re
import sys
from pathlib import Path

import anthropic
from playwright.async_api import async_playwright

import database as db

# Load .env manually so it always works regardless of working directory
_env_path = Path(__file__).parent / ".env"
if _env_path.exists():
    for _line in _env_path.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ[_k.strip()] = _v.strip()

AUTH_STATE_FILE = Path("auth_state.json")
HAIKU_MODEL  = "claude-haiku-4-5-20251001"
SONNET_MODEL = "claude-sonnet-4-6"

EXTRACT_PROMPT = """\
This is a screenshot of a multiple-choice quiz question. Extract only the question text and the four option texts.

Return a single JSON object (no markdown fences, no extra text):
{
  "question_text": "<full question text>",
  "option_a": "<text for option A only, no explanation>",
  "option_b": "<text for option B only, no explanation>",
  "option_c": "<text for option C only, no explanation>",
  "option_d": "<text for option D only, no explanation>"
}
"""

ANSWER_PROMPT = """\
This screenshot shows a completed multiple-choice quiz question. The results are displayed visually:
- The CORRECT answer has a GREEN border, green background, or a green ✓ checkmark next to it
- The answer the USER CHOSE (if wrong) has a RED border, red background, or a red ✗ mark next to it
- If the user answered correctly, only a green indicator is visible and there is no red one

Examine each option (A, B, C, D) carefully and identify their border/background colours.

Return ONLY this JSON object, nothing else:
{"correct_answer": "<letter of the GREEN option>", "user_answer": "<letter of the RED option, or same as correct_answer if no red>"}
"""

BLOOM_PROMPT = """\
Classify this question into one Bloom's level. Reply with a single word only — no punctuation, no explanation.

Question: {question}
Options: A) {a}  B) {b}  C) {c}  D) {d}

Choose exactly one:
- recall (facts, definitions, terminology)
- application (processes, sequences, mechanisms)
- analysis (reasoning, clinical judgment, "most likely", "best explains")

Reply with one word: recall, application, or analysis.
"""


def _b64(data: bytes) -> str:
    return base64.standard_b64encode(data).decode()


async def ensure_auth(playwright):
    """Return a browser context. Launches login flow on first run."""
    browser = await playwright.chromium.launch(
        headless=False,
        args=["--disable-blink-features=AutomationControlled"],
    )

    if AUTH_STATE_FILE.exists():
        context = await browser.new_context(storage_state=str(AUTH_STATE_FILE))
        print("Loaded saved auth state.")
    else:
        print("\nNo saved login found.")
        print("A browser window will open — log in to Google, then press Enter here.\n")
        context = await browser.new_context()
        # Hide automation indicators so Google allows login
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        page = await context.new_page()
        await page.goto("https://notebooklm.google.com")
        input("Press Enter once you are logged in to NotebookLM... ")
        await context.storage_state(path=str(AUTH_STATE_FILE))
        print("Auth saved to auth_state.json — future runs will be automatic.\n")

    return browser, context


async def find_counter_text(page) -> str | None:
    """Search all text nodes including shadow DOM for an X / Y pattern."""
    result = await page.evaluate("""() => {
        function search(root) {
            const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
            let node;
            while ((node = walker.nextNode())) {
                const t = node.textContent.trim();
                if (/^\\d+\\s*\\/\\s*\\d+$/.test(t)) return t;
            }
            for (const el of root.querySelectorAll('*')) {
                if (el.shadowRoot) {
                    const found = search(el.shadowRoot);
                    if (found) return found;
                }
            }
            return null;
        }
        return search(document.body);
    }""")
    return result


async def get_question_count(page) -> int:
    """Parse 'X / Y' counter, fall back to asking the user."""
    text = await find_counter_text(page)
    if text:
        match = re.search(r"(\d+)\s*/\s*(\d+)", text)
        if match:
            return int(match.group(2))
    # Manual fallback
    print("\nCould not auto-detect question count.")
    while True:
        raw = input("How many questions are in this quiz? (e.g. 40): ").strip()
        if raw.isdigit() and int(raw) > 0:
            return int(raw)
        print("Please enter a number.")


async def navigate_to_question_one(page):
    """Click Previous until we reach question 1, or do nothing if already there."""
    for _ in range(60):
        text = await find_counter_text(page)
        if text:
            match = re.search(r"(\d+)\s*/\s*(\d+)", text)
            if match and int(match.group(1)) == 1:
                return
        try:
            prev = page.get_by_role("button", name=re.compile("previous", re.I))
            if await prev.count() == 0:
                break  # No Previous button — already at Q1
            await prev.click(timeout=3000)
            await page.wait_for_timeout(700)
        except Exception:
            break


_CORRECT_RE = re.compile(
    r"that.?s right|right answer|(?<!not )\bcorrect[!.]?\s*$|that is correct|"
    r"well done|you.?re right|great job|"
    r"[✓✔☑✅]",
    re.I,
)
_WRONG_RE = re.compile(
    r"not quite|\bincorrect[!.]?\s*$|that.?s (not|wrong)|\bwrong[!.]?\s*$|"
    r"try again|\bnot correct\b|"
    r"[✗✘✕☓❌]",
    re.I,
)
# Matches "A." "A)" "A:" "A -" "(A)" at the start of a string
_OPTION_RE = re.compile(r"^\(?([A-D])\)?[\.\)\:\-\s]", re.I)


async def get_answers_from_dom(page) -> dict | None:
    """
    Read correct/user answer from the DOM, including shadow roots and aria-labels.
    Returns {correct_answer, user_answer} or None if detection fails.
    """
    lines = await page.evaluate("""() => {
        function collect(root, out) {
            const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
            let node;
            while ((node = walker.nextNode())) {
                const t = node.textContent.trim();
                if (t) out.push(t);
            }
            for (const el of root.querySelectorAll('*')) {
                if (el.shadowRoot) collect(el.shadowRoot, out);
            }
        }
        const out = [];
        collect(document.body, out);
        return out;
    }""")

    correct_letter = None
    wrong_letter   = None
    current_letter = None

    for line in lines:
        stripped = line.strip()
        # Option text lines (A. / B) / (C) etc.) update the tracker but aren't feedback
        m = _OPTION_RE.match(stripped)
        if m:
            current_letter = m.group(1).upper()
            continue

        # Feedback labels ("Not quite", "Right answer") are always short.
        # Explanation sentences (40-120 chars) can contain the same words mid-sentence
        # and must be ignored, otherwise they corrupt the result.
        if len(stripped) > 50:
            continue

        if _CORRECT_RE.search(stripped) and current_letter:
            correct_letter = current_letter
        if _WRONG_RE.search(stripped) and current_letter:
            wrong_letter = current_letter

    if correct_letter:
        user_answer = wrong_letter if wrong_letter else correct_letter
        return {"correct_answer": correct_letter, "user_answer": user_answer}
    return None


async def _click_next(page) -> bool:
    """Click the Next button, searching shadow DOM if needed."""
    # Try JS shadow-DOM traversal first — most reliable for NotebookLM
    clicked = await page.evaluate("""() => {
        function findNext(root) {
            for (const el of root.querySelectorAll('button, [role="button"]')) {
                if (/^next$/i.test((el.textContent || '').trim()) ||
                    /^next$/i.test((el.getAttribute('aria-label') || '').trim())) {
                    el.click();
                    return true;
                }
                if (el.shadowRoot) {
                    if (findNext(el.shadowRoot)) return true;
                }
            }
            for (const el of root.querySelectorAll('*')) {
                if (el.shadowRoot && findNext(el.shadowRoot)) return true;
            }
            return false;
        }
        return findNext(document.body);
    }""")
    if clicked:
        await page.wait_for_timeout(900)
        return True

    # Playwright fallbacks
    for locator in [
        page.get_by_role("button", name=re.compile("^next$", re.I)),
        page.locator("button:has-text('Next')"),
    ]:
        try:
            if await locator.count() > 0:
                await locator.last.click(timeout=2000)
                await page.wait_for_timeout(900)
                return True
        except Exception:
            continue

    # Last resort: arrow key
    await page.keyboard.press("ArrowRight")
    await page.wait_for_timeout(900)
    return True  # optimistic


async def _wait_for_feedback(page, timeout_ms: int = 5000):
    """Poll until at least one feedback indicator appears in the DOM."""
    import time
    deadline = time.monotonic() + timeout_ms / 1000
    feedback_re = re.compile(
        r"right answer|not quite|incorrect|well done|you.?re right|great job|[✓✔✅✗✘❌]",
        re.I,
    )
    while time.monotonic() < deadline:
        texts = await page.evaluate("""() => {
            const out = [];
            function collect(root) {
                const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
                let n;
                while ((n = w.nextNode())) { const t = n.textContent.trim(); if (t) out.push(t); }
                for (const el of root.querySelectorAll('*'))
                    if (el.shadowRoot) collect(el.shadowRoot);
            }
            collect(document.body);
            return out;
        }""")
        if any(feedback_re.search(t) for t in texts):
            return
        await page.wait_for_timeout(300)


async def scrape_question(page, client: anthropic.Anthropic) -> dict:
    """Screenshot the current question, extract data, then classify Bloom's level."""
    # Wait until result indicators are visible before screenshotting
    await _wait_for_feedback(page)

    # Zoom out so all 4 options and their result indicators are visible
    await page.evaluate("document.body.style.zoom='0.8'")
    await page.wait_for_timeout(300)
    screenshot_bytes = await page.screenshot(full_page=False)
    await page.evaluate("document.body.style.zoom='1'")

    img_content = {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": _b64(screenshot_bytes)},
    }

    # Step 1a: extract question text and options (Haiku — cheap text task)
    resp1 = client.messages.create(
        model=HAIKU_MODEL,
        max_tokens=512,
        messages=[{"role": "user", "content": [img_content, {"type": "text", "text": EXTRACT_PROMPT}]}],
    )
    raw = resp1.content[0].text.strip()
    raw = re.sub(r"^```[a-z]*\n?", "", raw)
    raw = re.sub(r"\n?```$", "", raw)
    data = json.loads(raw)

    # Step 1b: detect correct/user answers (Sonnet — better at reading colours)
    resp2 = client.messages.create(
        model=SONNET_MODEL,
        max_tokens=64,
        messages=[{"role": "user", "content": [img_content, {"type": "text", "text": ANSWER_PROMPT}]}],
    )
    raw2 = resp2.content[0].text.strip()
    raw2 = re.sub(r"^```[a-z]*\n?", "", raw2)
    raw2 = re.sub(r"\n?```$", "", raw2)
    try:
        ans = json.loads(raw2)
        ca = ans.get("correct_answer", "").strip().upper()
        ua = ans.get("user_answer", "").strip().upper()
        if ca in ("A", "B", "C", "D") and ua in ("A", "B", "C", "D"):
            data["correct_answer"] = ca
            data["user_answer"] = ua
        else:
            raise ValueError("invalid letters")
    except Exception:
        # Last fallback: DOM text detection
        dom_answers = await get_answers_from_dom(page)
        if dom_answers:
            data["correct_answer"] = dom_answers["correct_answer"]
            data["user_answer"] = dom_answers["user_answer"]

    # Step 2: classify Bloom's level from question text
    bloom_prompt = BLOOM_PROMPT.format(
        question=data.get("question_text", ""),
        a=data.get("option_a", ""),
        b=data.get("option_b", ""),
        c=data.get("option_c", ""),
        d=data.get("option_d", ""),
    )
    bloom_response = client.messages.create(
        model=HAIKU_MODEL,
        max_tokens=128,
        messages=[{"role": "user", "content": bloom_prompt}],
    )
    bloom_raw = bloom_response.content[0].text.strip().lower()
    if "analysis" in bloom_raw:
        data["bloom_level"] = "analysis"
    elif "application" in bloom_raw:
        data["bloom_level"] = "application"
    else:
        data["bloom_level"] = "recall"

    return data


def auto_map_minor_topic(client: anthropic.Anthropic, question: dict, minor_topics: list) -> int | None:
    """Pick the best-matching minor topic for a question. Returns minor_topic_id or None."""
    if not minor_topics:
        return None
    topics_text = "\n".join(
        f"{i+1}. {mt['name']}" for i, mt in enumerate(minor_topics)
    )
    prompt = (
        f"Match this quiz question to the single most relevant minor topic.\n"
        f"Reply with just the number, nothing else.\n\n"
        f"Question: {question.get('question_text', '')}\n"
        f"Options: A) {question.get('option_a','')}  B) {question.get('option_b','')}  "
        f"C) {question.get('option_c','')}  D) {question.get('option_d','')}\n\n"
        f"Minor topics:\n{topics_text}\n\n"
        f"Reply with a single number only."
    )
    try:
        response = client.messages.create(
            model=HAIKU_MODEL,
            max_tokens=8,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.content[0].text.strip()
        match = re.search(r"\d+", raw)
        if match:
            idx = int(match.group())
            if 1 <= idx <= len(minor_topics):
                return minor_topics[idx - 1]["id"]
    except Exception:
        pass
    return None


def auto_map_outcome(client: anthropic.Anthropic, question: dict, outcomes: list) -> int | None:
    """Use Claude to match a question to the most relevant learning outcome.
    Always returns the best match — never None if outcomes exist."""
    if not outcomes:
        return None
    bloom = question.get("bloom_level", "recall")
    outcomes_text = "\n".join(
        f"{i+1}. [{o['bloom_level']}] {o['name']}"
        for i, o in enumerate(outcomes)
    )
    prompt = f"""\
Match this quiz question to the single most relevant learning outcome below.
The question is classified as Bloom's level: {bloom}.
Prefer outcomes whose topic matches the question content.
You MUST pick one — reply with just the number, nothing else.

Question: {question.get('question_text', '')}
Options: A) {question.get('option_a','')}  B) {question.get('option_b','')}  C) {question.get('option_c','')}  D) {question.get('option_d','')}

Learning outcomes (format: [bloom_level] description):
{outcomes_text}

Reply with a single number only.
"""
    try:
        response = client.messages.create(
            model=HAIKU_MODEL,
            max_tokens=8,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.content[0].text.strip()
        match = re.search(r"\d+", raw)
        if match:
            idx = int(match.group())
            if 1 <= idx <= len(outcomes):
                return outcomes[idx - 1]["id"]
    except Exception:
        pass
    # Fallback: return first outcome rather than None
    return outcomes[0]["id"]


def pick_from_list(prompt_text: str, items: list, name_key: str) -> int | None:
    """CLI list-picker. Returns item id or None to skip."""
    if not items:
        print(f"  No {prompt_text} found — add them via the dashboard first.")
        return None
    print(f"\n{prompt_text}:")
    for i, item in enumerate(items, 1):
        print(f"  {i}. {item[name_key]}")
    print("  0. Skip")
    while True:
        raw = input("  Choice: ").strip()
        if raw == "0":
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(items):
            return items[int(raw) - 1]["id"]
        print("  Invalid choice, try again.")


async def main():
    if len(sys.argv) < 2:
        print("Usage: python import_quiz.py <notebook_url>")
        print("Example: python import_quiz.py \"https://notebooklm.google.com/notebook/abc-123\"")
        sys.exit(1)

    notebook_url = sys.argv[1]
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key or api_key == "your_api_key_here":
        print("ERROR: Set ANTHROPIC_API_KEY in your .env file.")
        sys.exit(1)

    db.init_db()
    client = anthropic.Anthropic(api_key=api_key)

    async with async_playwright() as playwright:
        browser, context = await ensure_auth(playwright)
        page = await context.new_page()

        print(f"\nNavigating to notebook...")
        await page.goto(notebook_url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(2000)

        print("\n" + "="*60)
        print("ACTION REQUIRED:")
        print("  1. Open the quiz panel on the right side of the page")
        print("  2. Click the expand icon (⤢) in the top-right of the")
        print("     quiz panel to make it full screen")
        print("  3. Navigate to question 1 (click Previous if needed)")
        print("  4. Make sure you can see the green/red answer indicators")
        print("="*60)
        input("\nPress Enter when question 1 is visible in full screen... ")

        total = await get_question_count(page)
        if total == 0:
            print("\nERROR: Could not detect question count. Make sure you're on the quiz review page.")
            await browser.close()
            sys.exit(1)

        print(f"Detected {total} questions. Navigating to question 1...")
        await navigate_to_question_one(page)

        questions = []
        for i in range(total):
            print(f"  Scraping question {i + 1}/{total}...", end=" ", flush=True)
            try:
                q = await scrape_question(page, client)
                questions.append(q)
                correct = q.get("correct_answer") == q.get("user_answer")
                print("✓" if correct else "✗")
            except Exception as e:
                print(f"FAILED ({e})")
                questions.append(None)

            # Advance to next question (skip on last)
            if i < total - 1:
                clicked = await _click_next(page)
                if not clicked:
                    print("  WARNING: Could not click Next, stopping early.")
                    break

        await browser.close()

    # Filter out failed scrapes
    valid = [q for q in questions if q is not None]
    correct_count = sum(1 for q in valid if q.get("correct_answer") == q.get("user_answer"))
    print(f"\nScraped {len(valid)}/{total} questions  —  {correct_count}/{len(valid)} correct")

    # ── Link to subject / topic ──────────────────────────────────────────────
    subjects = db.get_subjects()
    subject_id = pick_from_list("Select subject", subjects, "name")

    topic_id = None
    if subject_id:
        topics = db.get_topics(subject_id)
        topic_id = pick_from_list("Select topic", topics, "name")

    from datetime import date
    session_name = input("\nSession name (press Enter for default): ").strip()
    if not session_name:
        session_name = f"NotebookLM Quiz — {date.today()}"

    # ── Save to database ─────────────────────────────────────────────────────
    session_id = db.create_session(session_name, "notebooklm", subject_id, topic_id)

    outcomes = db.get_all_outcomes()
    outcome_map = {o["id"]: o for o in outcomes}

    # Filter outcomes to selected topic/subject for mapping prompt
    if topic_id:
        relevant_outcomes = [o for o in outcomes if o["topic_id"] == topic_id]
    elif subject_id:
        relevant_outcomes = [o for o in outcomes if o["subject_id"] == subject_id]
    else:
        relevant_outcomes = outcomes

    if not relevant_outcomes:
        print("\nNOTE: No learning outcomes found for this topic.")
        print("Add outcomes in the dashboard Setup tab, then re-import.")

    # Cache minor topics per outcome to avoid repeated DB lookups
    minor_topics_cache: dict[int, list] = {}

    print(f"\nAuto-mapping {len(valid)} questions to learning outcomes + minor topics...")
    for idx, q in enumerate(valid, 1):
        outcome_id = auto_map_outcome(client, q, relevant_outcomes) if relevant_outcomes else None
        label = next((o["name"] for o in relevant_outcomes if o["id"] == outcome_id), "unmapped")

        minor_topic_id = None
        minor_label = ""
        if outcome_id is not None:
            if outcome_id not in minor_topics_cache:
                minor_topics_cache[outcome_id] = db.get_minor_topics(outcome_id)
            mts = minor_topics_cache[outcome_id]
            minor_topic_id = auto_map_minor_topic(client, q, mts)
            if minor_topic_id:
                minor_label = next((mt["name"] for mt in mts if mt["id"] == minor_topic_id), "")

        print(f"  Q{idx}: {label}" + (f" → {minor_label}" if minor_label else ""))

        db.create_question(
            session_id=session_id,
            text=q["question_text"],
            option_a=q.get("option_a"),
            option_b=q.get("option_b"),
            option_c=q.get("option_c"),
            option_d=q.get("option_d"),
            correct_answer=q["correct_answer"],
            user_answer=q["user_answer"],
            bloom_level=q.get("bloom_level", "recall"),
            outcome_id=outcome_id,
            minor_topic_id=minor_topic_id,
        )

    # Spaced repetition: grade due reviews / schedule newly graduated topics.
    try:
        db.schedule_after_session(session_id)
    except Exception as exc:
        print(f"[spaced-rep] scheduling failed for session {session_id}: {exc}")

    print(f"\nDone! Imported {len(valid)} questions as \"{session_name}\".")
    print("Open the dashboard to view your Bloom's breakdown and due-for-review list.")


if __name__ == "__main__":
    asyncio.run(main())
