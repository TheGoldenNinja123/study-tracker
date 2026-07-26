// ── To-Do list (Today page) + Obsidian vault integration ─────────────────────

let _todos = [];
let _obsidianNotes = [];

// ── To-dos ────────────────────────────────────────────────────────────────────

async function loadTodos() {
  _todos = await api("/api/todos");
  renderTodos();
}

function renderTodos() {
  const el = document.getElementById("todo-list");
  if (!el) return;
  const clearBtn = document.getElementById("todo-clear-done");
  if (clearBtn) clearBtn.style.display = _todos.some(t => t.done) ? "" : "none";

  if (!_todos.length) {
    el.innerHTML = '<div class="empty" style="padding:10px 0">Nothing on the list.</div>';
    return;
  }
  const today = todayAEST();
  el.innerHTML = _todos.map(t => {
    const overdue = !t.done && t.due_date && t.due_date < today;
    const dueToday = !t.done && t.due_date === today;
    const due = t.due_date
      ? `<span class="todo-due ${overdue ? "todo-due--overdue" : dueToday ? "todo-due--today" : ""}">
           ${overdue ? "overdue · " : ""}${t.due_date.slice(5).replace("-", "/")}</span>`
      : "";
    return `
    <div class="todo-row ${t.done ? "todo-row--done" : ""}">
      <input type="checkbox" ${t.done ? "checked" : ""} onchange="todoToggle(${t.id}, this.checked)">
      <span class="todo-text">${esc(t.text)}</span>
      ${due}
      <button class="btn btn-ghost todo-del" onclick="todoDelete(${t.id})">✕</button>
    </div>`;
  }).join("");
}

async function todoAdd() {
  const textEl = document.getElementById("todo-new-text");
  const dueEl  = document.getElementById("todo-new-due");
  const text = textEl.value.trim();
  if (!text) { textEl.focus(); return; }
  await api("/api/todos", { method: "POST",
    body: { text, due_date: dueEl.value || null } });
  textEl.value = "";
  dueEl.value = "";
  await loadTodos();
  textEl.focus();
}

async function todoToggle(id, done) {
  await api(`/api/todos/${id}`, { method: "PATCH", body: { done } });
  await loadTodos();
}

async function todoDelete(id) {
  await api(`/api/todos/${id}`, { method: "DELETE" });
  await loadTodos();
}

async function todoClearDone() {
  await api("/api/todos/clear-done", { method: "POST" });
  await loadTodos();
}

// ── Obsidian: daily study log export ──────────────────────────────────────────

async function exportStudyLog() {
  const status = document.getElementById("todo-status");
  if (status) status.textContent = "Writing study log to vault…";
  try {
    const r = await api("/api/obsidian/study-log", { method: "POST", body: {} });
    if (status) {
      status.textContent = `✓ Saved to ${r.path}`;
      setTimeout(() => { if (status.textContent.startsWith("✓")) status.textContent = ""; }, 5000);
    }
  } catch (e) {
    if (status) status.textContent = "Export failed: " + e.message;
  }
}

// ── Obsidian: attach note as notebook source ──────────────────────────────────

let _obsidianOnPick = null;   // null = default behaviour (attach to notebook)

async function openObsidianPicker(onPick) {
  _obsidianOnPick = onPick || null;
  const backdrop = document.getElementById("obsidian-modal-backdrop");
  backdrop.style.display = "flex";
  const list = document.getElementById("obsidian-note-list");
  list.innerHTML = '<div class="empty">Loading…</div>';
  try {
    _obsidianNotes = await api("/api/obsidian/notes?folder=University");
  } catch (e) {
    list.innerHTML = `<div class="empty">Vault unavailable: ${esc(e.message)}</div>`;
    return;
  }
  document.getElementById("obsidian-search").value = "";
  renderObsidianNotes(_obsidianNotes);
}

function closeObsidianPicker() {
  document.getElementById("obsidian-modal-backdrop").style.display = "none";
}

function filterObsidianNotes() {
  const q = document.getElementById("obsidian-search").value.trim().toLowerCase();
  renderObsidianNotes(!q ? _obsidianNotes
    : _obsidianNotes.filter(n => n.path.toLowerCase().includes(q)));
}

function renderObsidianNotes(notes) {
  const list = document.getElementById("obsidian-note-list");
  if (!notes.length) {
    list.innerHTML = '<div class="empty">No matching notes.</div>';
    return;
  }
  list.innerHTML = notes.slice(0, 120).map(n => `
    <div class="obsidian-note" onclick="attachObsidianNote('${esc(n.path).replace(/'/g, "\\'")}', this)">
      <div>
        <div class="obsidian-note-name">${esc(n.name)}</div>
        <div class="obsidian-note-folder">${esc(n.folder)}</div>
      </div>
      <span class="obsidian-note-size">${(n.size / 1024).toFixed(1)} kB</span>
    </div>`).join("");
}

async function attachObsidianNote(path, el) {
  if (_obsidianOnPick) {
    closeObsidianPicker();
    const cb = _obsidianOnPick;
    _obsidianOnPick = null;
    cb(path);
    return;
  }
  if (!_currentNotebookId) return;
  el.style.opacity = "0.5";
  try {
    await api("/api/obsidian/attach", { method: "POST",
      body: { notebook_id: _currentNotebookId, path } });
    closeObsidianPicker();
    await openNotebook(_currentNotebookId);   // refresh source list
  } catch (e) {
    el.style.opacity = "1";
    alert("Attach failed: " + e.message);
  }
}
