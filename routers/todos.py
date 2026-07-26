"""Personal to-do list CRUD."""

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import database as db

router = APIRouter()


class TodoIn(BaseModel):
    text: str
    due_date: Optional[str] = None   # YYYY-MM-DD

class TodoPatch(BaseModel):
    text: Optional[str] = None
    due_date: Optional[str] = None
    clear_due: bool = False
    done: Optional[bool] = None


@router.get("/api/todos")
def list_todos():
    return db.get_todos()


@router.post("/api/todos", status_code=201)
def create_todo(body: TodoIn):
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Task text is required.")
    tid = db.create_todo(text, body.due_date)
    return {"id": tid}


@router.patch("/api/todos/{todo_id}", status_code=204)
def update_todo(todo_id: int, body: TodoPatch):
    if body.done is not None:
        db.set_todo_done(todo_id, body.done)
    due = None if body.clear_due else ("__unset__" if body.due_date is None else body.due_date)
    if body.text is not None or due != "__unset__":
        db.update_todo(todo_id, text=body.text, due_date=due)


@router.delete("/api/todos/{todo_id}", status_code=204)
def delete_todo(todo_id: int):
    db.delete_todo(todo_id)


@router.post("/api/todos/clear-done")
def clear_done():
    return {"cleared": db.clear_done_todos()}
