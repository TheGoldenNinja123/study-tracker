"""Connection management, schema setup, and shared query helpers."""

import json
import sqlite3
from datetime import datetime

DB_PATH = "study_tracker.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn



def init_db():
    conn = get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS subjects (
            id   INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        );

        CREATE TABLE IF NOT EXISTS topics (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            subject_id INTEGER NOT NULL,
            name       TEXT NOT NULL,
            FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS learning_outcomes (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            topic_id    INTEGER NOT NULL,
            name        TEXT NOT NULL,
            bloom_level TEXT NOT NULL DEFAULT 'recall',
            FOREIGN KEY (topic_id) REFERENCES topics(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS quiz_sessions (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            source_type TEXT NOT NULL,
            subject_id  INTEGER,
            topic_id    INTEGER,
            created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (subject_id) REFERENCES subjects(id),
            FOREIGN KEY (topic_id)   REFERENCES topics(id)
        );

        CREATE TABLE IF NOT EXISTS questions (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id     INTEGER NOT NULL,
            text           TEXT NOT NULL,
            option_a       TEXT,
            option_b       TEXT,
            option_c       TEXT,
            option_d       TEXT,
            correct_answer TEXT NOT NULL,
            user_answer    TEXT NOT NULL,
            bloom_level    TEXT NOT NULL DEFAULT 'recall',
            outcome_id     INTEGER,
            created_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (session_id) REFERENCES quiz_sessions(id) ON DELETE CASCADE,
            FOREIGN KEY (outcome_id) REFERENCES learning_outcomes(id)
        );

        CREATE TABLE IF NOT EXISTS confidence_ratings (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            outcome_id INTEGER NOT NULL,
            phase      TEXT NOT NULL,
            mechanism  INTEGER NOT NULL,
            structure  INTEGER NOT NULL,
            rated_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (outcome_id) REFERENCES learning_outcomes(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS minor_topics (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            outcome_id INTEGER NOT NULL,
            name       TEXT NOT NULL,
            source_pdf TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (outcome_id) REFERENCES learning_outcomes(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS minor_topic_ratings (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            minor_topic_id  INTEGER NOT NULL,
            phase           TEXT NOT NULL,
            mechanism       INTEGER NOT NULL,
            structure       INTEGER NOT NULL,
            rated_at        TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (minor_topic_id) REFERENCES minor_topics(id) ON DELETE CASCADE
        );
    """)
    conn.commit()
    try:
        conn.execute("ALTER TABLE questions ADD COLUMN minor_topic_id INTEGER REFERENCES minor_topics(id)")
        conn.commit()
    except Exception:
        pass

    # Migration: mark minor topics that have no quiz-able content
    try:
        conn.execute("ALTER TABLE minor_topics ADD COLUMN no_content INTEGER NOT NULL DEFAULT 0")
        conn.commit()
    except Exception:
        pass

    # Migration: add notebook_id to quiz_sessions for unit-scoping
    try:
        conn.execute("ALTER TABLE quiz_sessions ADD COLUMN notebook_id INTEGER REFERENCES notebooks(id)")
        conn.commit()
    except Exception:
        pass

    # Migration: add what_clicked and tomorrow_focus to planner_reflections
    for col in ("what_clicked TEXT", "tomorrow_focus TEXT"):
        try:
            conn.execute(f"ALTER TABLE planner_reflections ADD COLUMN {col}")
            conn.commit()
        except Exception:
            pass

    # Backfill notebook_id for existing notebook sessions by matching session name prefix to notebook name
    notebooks = conn.execute("SELECT id, name FROM notebooks").fetchall()
    for nb in notebooks:
        conn.execute("""
            UPDATE quiz_sessions
            SET notebook_id = ?
            WHERE notebook_id IS NULL
              AND source_type = 'notebook'
              AND name LIKE ?
        """, (nb["id"], nb["name"] + " %"))
    conn.commit()

    # ── Units ─────────────────────────────────────────────────────────────────
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS units (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            planner_key TEXT,
            created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );
    """)
    conn.commit()

    # Migration: add unit_id to subjects
    try:
        conn.execute("ALTER TABLE subjects ADD COLUMN unit_id INTEGER REFERENCES units(id)")
        conn.commit()
    except Exception:
        pass

    # Migration: exam date per unit (YYYY-MM-DD) — drives exam-aware review compression
    try:
        conn.execute("ALTER TABLE units ADD COLUMN exam_date TEXT")
        conn.commit()
    except Exception:
        pass

    # Migration: add unit_id to notebooks
    try:
        conn.execute("ALTER TABLE notebooks ADD COLUMN unit_id INTEGER REFERENCES units(id)")
        conn.commit()
    except Exception:
        pass

    # Seed default unit if none exist
    existing_units = conn.execute("SELECT COUNT(*) FROM units").fetchone()[0]
    if existing_units == 0:
        cur = conn.execute(
            "INSERT INTO units (name, planner_key) VALUES (?, ?)",
            ("Human Structure & Function", "MHHS1002")
        )
        default_unit_id = cur.lastrowid
        conn.commit()
        conn.execute("UPDATE subjects SET unit_id = ? WHERE unit_id IS NULL", (default_unit_id,))
        conn.execute("UPDATE notebooks SET unit_id = ? WHERE unit_id IS NULL", (default_unit_id,))
        conn.commit()

    # ── Notebooks ─────────────────────────────────────────────────────────────
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS notebooks (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            description TEXT,
            created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS notebook_sources (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            notebook_id    INTEGER NOT NULL,
            task_id        TEXT,
            filename       TEXT,
            unit           TEXT,
            title          TEXT,
            extracted_text TEXT,
            extracted_at   TEXT,
            created_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (notebook_id) REFERENCES notebooks(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS past_papers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            title TEXT,
            extracted_questions TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        -- Manual topic tags on a PDF source. A PDF maps to 1 topic (sometimes 2),
        -- which anchors quiz generation to that topic's micro-topics — no guessing.
        CREATE TABLE IF NOT EXISTS notebook_source_topics (
            source_id INTEGER NOT NULL,
            topic_id  INTEGER NOT NULL,
            PRIMARY KEY (source_id, topic_id),
            FOREIGN KEY (source_id) REFERENCES notebook_sources(id) ON DELETE CASCADE,
            FOREIGN KEY (topic_id)  REFERENCES topics(id) ON DELETE CASCADE
        );
    """)
    conn.commit()

    # Migrate analysis → integration bloom level
    conn.execute("UPDATE learning_outcomes SET bloom_level = 'integration' WHERE bloom_level = 'analysis'")
    conn.execute("UPDATE questions SET bloom_level = 'integration' WHERE bloom_level = 'analysis'")
    conn.commit()

    # Add unit_id to past_papers if not yet present
    try:
        conn.execute("ALTER TABLE past_papers ADD COLUMN unit_id INTEGER REFERENCES units(id)")
        conn.commit()
    except Exception:
        pass  # column already exists

    # Flashcards — recall-only cards generated from wrong quiz answers, per unit
    conn.execute("""
        CREATE TABLE IF NOT EXISTS flashcards (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            unit_id            INTEGER NOT NULL,
            source_question_id INTEGER,
            minor_topic_id     INTEGER,
            outcome_id         INTEGER,
            front              TEXT NOT NULL,
            back               TEXT NOT NULL,
            times_seen         INTEGER NOT NULL DEFAULT 0,
            times_correct      INTEGER NOT NULL DEFAULT 0,
            last_reviewed      TEXT,
            next_due           TEXT,
            interval_days      INTEGER NOT NULL DEFAULT 1,
            ease_factor        REAL NOT NULL DEFAULT 2.5,
            archived           INTEGER NOT NULL DEFAULT 0,
            created_at         TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (unit_id)            REFERENCES units(id)          ON DELETE CASCADE,
            FOREIGN KEY (source_question_id) REFERENCES questions(id)      ON DELETE SET NULL,
            FOREIGN KEY (minor_topic_id)     REFERENCES minor_topics(id)   ON DELETE SET NULL,
            FOREIGN KEY (outcome_id)         REFERENCES learning_outcomes(id) ON DELETE SET NULL
        )
    """)
    conn.commit()
    # Index for unit-scoped lookups
    conn.execute("CREATE INDEX IF NOT EXISTS idx_flashcards_unit ON flashcards(unit_id, archived)")
    conn.commit()

    # Daily focus table — committed session focus topics per unit per day
    conn.execute("""
        CREATE TABLE IF NOT EXISTS daily_focus (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            unit_id         INTEGER NOT NULL,
            minor_topic_id  INTEGER NOT NULL,
            focus_date      TEXT NOT NULL,
            checked_off     INTEGER NOT NULL DEFAULT 0,
            checked_at      TEXT,
            created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (unit_id)        REFERENCES units(id)        ON DELETE CASCADE,
            FOREIGN KEY (minor_topic_id) REFERENCES minor_topics(id) ON DELETE CASCADE
        )
    """)
    conn.commit()

    # App activity — accumulated seconds spent in the app per calendar day.
    # Questions-completed-per-day is derived from questions.created_at, so only
    # time needs its own store. One row per local calendar day.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS app_activity (
            activity_date TEXT PRIMARY KEY,           -- YYYY-MM-DD (local)
            seconds_spent INTEGER NOT NULL DEFAULT 0,
            updated_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        )
    """)
    conn.commit()

    # Spaced repetition — one review schedule per graduated (strong/mastered)
    # minor topic. Quiz sessions grade reviews; see database/spaced_repetition.py.
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS topic_reviews (
            minor_topic_id INTEGER PRIMARY KEY REFERENCES minor_topics(id) ON DELETE CASCADE,
            next_due       TEXT NOT NULL,                 -- YYYY-MM-DD (local)
            interval_days  REAL NOT NULL DEFAULT 3,
            ease_factor    REAL NOT NULL DEFAULT 2.5,
            last_reviewed  TEXT,
            review_count   INTEGER NOT NULL DEFAULT 0,
            lapses         INTEGER NOT NULL DEFAULT 0,
            created_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );
        CREATE INDEX IF NOT EXISTS idx_topic_reviews_due ON topic_reviews(next_due);
    """)
    conn.commit()

    conn.close()

    # Seed schedules for topics that graduated before this table existed
    # (import here — spaced_repetition imports get_conn from this module).
    from .spaced_repetition import backfill_topic_reviews
    seeded = backfill_topic_reviews()
    if seeded:
        print(f"[spaced-rep] backfilled review schedules for {seeded} graduated topics")



def _build_filter(subject_id, topic_id, unit_id=None):
    if topic_id:
        return "WHERE lo.topic_id = ?", [topic_id]
    if subject_id:
        return "WHERE t.subject_id = ?", [subject_id]
    if unit_id:
        return "WHERE s.unit_id = ?", [unit_id]
    return "", []



def init_planner_table():
    conn = get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS planner_reflections (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            date            TEXT NOT NULL UNIQUE,
            energy          INTEGER,
            confusion       TEXT,
            incomplete_json TEXT,
            created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS planner_topic_confidence (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            date       TEXT NOT NULL,
            topic      TEXT NOT NULL,
            unit       TEXT NOT NULL,
            mechanism  INTEGER,
            structure  INTEGER,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            UNIQUE(date, topic, unit)
        );
    """)
    conn.commit()
    conn.close()

