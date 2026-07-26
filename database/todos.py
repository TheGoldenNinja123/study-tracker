"""Personal to-do list (separate from generated planner tasks)."""

from .core import get_conn


def init_todo_table():
    conn = get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS todos (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            text         TEXT NOT NULL,
            due_date     TEXT,
            done         INTEGER NOT NULL DEFAULT 0,
            created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            completed_at TIMESTAMP
        );
    """)
    conn.commit()
    conn.close()


def get_todos(include_done=True):
    conn = get_conn()
    where = "" if include_done else "WHERE done = 0"
    rows = conn.execute(f"""
        SELECT * FROM todos {where}
        ORDER BY done ASC,
                 CASE WHEN due_date IS NULL THEN 1 ELSE 0 END,
                 due_date ASC,
                 id DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def create_todo(text, due_date=None):
    conn = get_conn()
    cur = conn.execute("INSERT INTO todos (text, due_date) VALUES (?, ?)", (text, due_date))
    conn.commit()
    tid = cur.lastrowid
    conn.close()
    return tid


def set_todo_done(todo_id, done):
    conn = get_conn()
    conn.execute("""
        UPDATE todos SET done = ?,
               completed_at = CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE NULL END
        WHERE id = ?
    """, (1 if done else 0, 1 if done else 0, todo_id))
    conn.commit()
    conn.close()


def update_todo(todo_id, text=None, due_date="__unset__"):
    conn = get_conn()
    if text is not None:
        conn.execute("UPDATE todos SET text = ? WHERE id = ?", (text, todo_id))
    if due_date != "__unset__":
        conn.execute("UPDATE todos SET due_date = ? WHERE id = ?", (due_date, todo_id))
    conn.commit()
    conn.close()


def delete_todo(todo_id):
    conn = get_conn()
    conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
    conn.commit()
    conn.close()


def clear_done_todos():
    conn = get_conn()
    cur = conn.execute("DELETE FROM todos WHERE done = 1")
    conn.commit()
    n = cur.rowcount
    conn.close()
    return n
