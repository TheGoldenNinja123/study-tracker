"""WAM calculator storage: units (credit points) and their assessments
(weight + mark; NULL mark = not yet completed)."""

from .core import get_conn


def init_wam_tables():
    conn = get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS wam_units (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            name          TEXT NOT NULL,
            credit_points REAL NOT NULL DEFAULT 10,
            created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS wam_assessments (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            wam_unit_id INTEGER NOT NULL REFERENCES wam_units(id) ON DELETE CASCADE,
            name        TEXT NOT NULL,
            weight      REAL NOT NULL,
            mark        REAL,
            sort_order  INTEGER NOT NULL DEFAULT 0
        );
    """)
    conn.commit()
    conn.close()


def get_wam_units():
    """All WAM units with their assessments nested."""
    conn = get_conn()
    units = [dict(r) for r in conn.execute(
        "SELECT * FROM wam_units ORDER BY id").fetchall()]
    rows = conn.execute(
        "SELECT * FROM wam_assessments ORDER BY wam_unit_id, sort_order, id").fetchall()
    conn.close()
    by_unit = {}
    for r in rows:
        by_unit.setdefault(r["wam_unit_id"], []).append(dict(r))
    for u in units:
        u["assessments"] = by_unit.get(u["id"], [])
    return units


def create_wam_unit(name, credit_points):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO wam_units (name, credit_points) VALUES (?, ?)",
        (name, credit_points))
    conn.commit()
    uid = cur.lastrowid
    conn.close()
    return uid


def update_wam_unit(unit_id, name=None, credit_points=None):
    conn = get_conn()
    if name is not None:
        conn.execute("UPDATE wam_units SET name = ? WHERE id = ?", (name, unit_id))
    if credit_points is not None:
        conn.execute("UPDATE wam_units SET credit_points = ? WHERE id = ?",
                     (credit_points, unit_id))
    conn.commit()
    conn.close()


def delete_wam_unit(unit_id):
    conn = get_conn()
    conn.execute("DELETE FROM wam_assessments WHERE wam_unit_id = ?", (unit_id,))
    conn.execute("DELETE FROM wam_units WHERE id = ?", (unit_id,))
    conn.commit()
    conn.close()


def create_wam_assessment(unit_id, name, weight, mark=None):
    conn = get_conn()
    row = conn.execute(
        "SELECT COALESCE(MAX(sort_order), -1) + 1 AS nxt FROM wam_assessments WHERE wam_unit_id = ?",
        (unit_id,)).fetchone()
    cur = conn.execute(
        "INSERT INTO wam_assessments (wam_unit_id, name, weight, mark, sort_order) VALUES (?, ?, ?, ?, ?)",
        (unit_id, name, weight, mark, row["nxt"]))
    conn.commit()
    aid = cur.lastrowid
    conn.close()
    return aid


def update_wam_assessment(assessment_id, name=None, weight=None, mark="__unset__"):
    """`mark` accepts None to clear a recorded mark, so a sentinel marks 'no change'."""
    conn = get_conn()
    if name is not None:
        conn.execute("UPDATE wam_assessments SET name = ? WHERE id = ?", (name, assessment_id))
    if weight is not None:
        conn.execute("UPDATE wam_assessments SET weight = ? WHERE id = ?", (weight, assessment_id))
    if mark != "__unset__":
        conn.execute("UPDATE wam_assessments SET mark = ? WHERE id = ?", (mark, assessment_id))
    conn.commit()
    conn.close()


def delete_wam_assessment(assessment_id):
    conn = get_conn()
    conn.execute("DELETE FROM wam_assessments WHERE id = ?", (assessment_id,))
    conn.commit()
    conn.close()
