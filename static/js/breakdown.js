// ── Assessment breakdown ───────────────────────────────────────────────────────

let _breakdownTaskId   = null;
let _breakdownPromptText = "";

function openBreakdownModal(taskId, editing = false) {
  _breakdownTaskId = taskId;
  const task = _plannerTasks.find(t => t.id === taskId);
  document.getElementById("breakdown-modal-title").textContent =
    editing ? `Edit Breakdown` : `Add Breakdown`;

  // Reset to step 1
  document.getElementById("breakdown-step-questions").style.display = "";
  document.getElementById("breakdown-step-prompt").style.display    = "none";
  document.getElementById("bd-question-status").style.display       = "none";
  document.getElementById("bd-response-status").style.display       = "none";
  document.getElementById("bd-response-text").value = "";

  // Pre-fill if editing existing breakdown
  const bd = task?.breakdown;
  document.getElementById("bd-description").value   = bd?.description  ?? "";
  document.getElementById("bd-draft-by").value      = bd?.draftBy      ?? "";
  document.getElementById("bd-review-days").value   = bd?.reviewDays   ?? 2;

  // Default draft-by to 2 days before deadline if available
  if (!bd && task?.dueDate) {
    const dueAEST = dateToAEST(task.dueDate);          // YYYY-MM-DD in Sydney time
    const d = new Date(dueAEST + 'T00:00:00Z');
    d.setUTCDate(d.getUTCDate() - 2);
    document.getElementById("bd-draft-by").value = d.toISOString().slice(0, 10);
  }

  document.getElementById("breakdown-modal-backdrop").style.display = "flex";
}

function closeBreakdownModal() {
  document.getElementById("breakdown-modal-backdrop").style.display = "none";
  _breakdownTaskId = null;
}

function generateBreakdownPrompt() {
  const description = document.getElementById("bd-description").value.trim();
  const draftBy     = document.getElementById("bd-draft-by").value;
  const reviewDays  = parseInt(document.getElementById("bd-review-days").value) || 2;
  const statusEl    = document.getElementById("bd-question-status");

  if (!description) {
    statusEl.textContent = "Please describe the assessment.";
    statusEl.style.display = "";
    return;
  }
  if (!draftBy) {
    statusEl.textContent = "Please set a draft completion date.";
    statusEl.style.display = "";
    return;
  }
  statusEl.style.display = "none";

  const task = _plannerTasks.find(t => t.id === _breakdownTaskId);
  const dueDate  = task?.dueDate  ?? "unknown";
  const daysLeft = task?.daysUntil ?? "unknown";
  const today    = todayAEST();

  _breakdownPromptText = `You are helping a student break down an assessment into a day-by-day action plan.

ASSESSMENT: ${task?.title ?? "Assessment"}
UNIT: ${task?.unit ?? ""}
DUE DATE: ${dueDate} (${daysLeft} days from today, ${today})
DRAFT COMPLETE BY: ${draftBy}
REVIEW/EDITING DAYS: ${reviewDays}

ASSESSMENT DOCUMENT:
${description}

Your job is to extract the actual required components directly from the assessment document above — not to invent or paraphrase tasks.

Rules:
- Each to-do title MUST come verbatim (or near-verbatim) from the document: use the assessment's own headings, sections, required components, and criteria exactly as written. Do not rename, reframe, or summarise them.
- If the document says "Section 1: Identify two body systems and explain their interaction", the title must be "Section 1: Identify two body systems and explain their interaction" — not "Research body systems".
- Only add generic preparation tasks (e.g. "Review feedback", "Final proofread") if the document contains no explicit structure to extract. Prefer document content always.
- Assign each task a due date between today (${today}) and the draft-complete date (${draftBy}), sequenced logically so earlier sections are due earlier.
- After the draft-complete date, add review/editing tasks spaced across the ${reviewDays} review day(s) before the final due date (${dueDate}).

Return ONLY a JSON array with this exact shape — no explanation, no markdown:
[
  {
    "title": "exact wording from the assessment document",
    "description": "1-2 sentences clarifying what this section requires, quoting the document where helpful",
    "dueDate": "YYYY-MM-DD"
  }
]`;

  document.getElementById("bd-prompt-text").textContent = _breakdownPromptText;
  document.getElementById("breakdown-step-questions").style.display = "none";
  document.getElementById("breakdown-step-prompt").style.display    = "";
}

function copyBreakdownPrompt() {
  navigator.clipboard.writeText(_breakdownPromptText);
  const btn = document.getElementById("bd-copy-btn");
  btn.textContent = "Copied!";
  setTimeout(() => { btn.textContent = "Copy Prompt"; }, 2000);
}

async function saveBreakdown() {
  const raw      = document.getElementById("bd-response-text").value.trim();
  const statusEl = document.getElementById("bd-response-status");

  if (!raw) {
    statusEl.textContent = "Paste Claude's JSON response first.";
    statusEl.style.color = "var(--danger)";
    statusEl.style.display = "";
    return;
  }

  let parsed;
  try {
    const match = raw.match(/\[[\s\S]*\]/);
    parsed = JSON.parse(match ? match[0] : raw);
    if (!Array.isArray(parsed)) throw new Error("Not an array");
  } catch {
    statusEl.textContent = "Could not parse JSON. Make sure you pasted only the array.";
    statusEl.style.color = "var(--danger)";
    statusEl.style.display = "";
    return;
  }

  const description = document.getElementById("bd-description").value.trim();
  const draftBy     = document.getElementById("bd-draft-by").value;
  const reviewDays  = parseInt(document.getElementById("bd-review-days").value) || 2;

  const subtasks = parsed.map((s, i) => ({
    id:          `sub-${_breakdownTaskId}-${i}`,
    title:       s.title       ?? `Task ${i + 1}`,
    description: s.description ?? "",
    dueDate:     s.dueDate     ?? null,
    completed:   false,
    order:       i,
  }));

  await fetch(`/api/planner/deadline/${encodeURIComponent(_breakdownTaskId)}/breakdown`, {
    method:  "POST",
    headers: { "Content-Type": "application/json" },
    body:    JSON.stringify({ description, draftBy, reviewDays, subtasks }),
  });

  closeBreakdownModal();
  await loadPlannerToday();
}

// ── PDF-based breakdown generation ────────────────────────────────────────────

let _regenTaskId = null;

function openRegenPdfPicker(taskId) {
  const task = _plannerTasks.find(t => t.id === taskId);
  const hasExisting = (task?.breakdown?.subtasks?.length ?? 0) > 0;
  if (hasExisting) {
    if (!confirm("This will replace your existing to-dos. Any completed items will be lost. Continue?")) return;
  }
  _regenTaskId = taskId;
  const input = document.getElementById("regen-pdf-input");
  input.value = "";
  input.click();
}

async function handleRegenPdfChange() {
  const input = document.getElementById("regen-pdf-input");
  const file  = input.files[0];
  if (!file || !_regenTaskId) return;

  const task = _plannerTasks.find(t => t.id === _regenTaskId);

  // Use existing draftBy if available, otherwise default to 2 days before deadline
  let draftBy = task?.breakdown?.draftBy ?? null;
  if (!draftBy && task?.dueDate) {
    const dueAEST = dateToAEST(task.dueDate);
    const d = new Date(dueAEST + 'T00:00:00Z');
    d.setUTCDate(d.getUTCDate() - 2);
    draftBy = d.toISOString().slice(0, 10);
  }
  if (!draftBy) {
    const d = new Date(todayAEST() + 'T00:00:00Z');
    d.setUTCDate(d.getUTCDate() + 7);
    draftBy = d.toISOString().slice(0, 10);
  }
  const reviewDays = task?.breakdown?.reviewDays ?? 2;

  // Show loading state on the card
  const card = document.querySelector(`.planner-card[data-task-id="${CSS.escape(_regenTaskId)}"]`);
  const regenBtn = card?.querySelector('button[onclick*="openRegenPdfPicker"]');
  if (regenBtn) { regenBtn.textContent = "Generating…"; regenBtn.disabled = true; }

  const taskId = _regenTaskId;
  _regenTaskId = null;

  try {
    const form = new FormData();
    form.append("file", file);
    form.append("draft_by", draftBy);
    form.append("review_days", String(reviewDays));

    const resp = await fetch(`/api/planner/deadline/${encodeURIComponent(taskId)}/breakdown/generate`, {
      method: "POST",
      body:   form,
    });

    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      alert("Failed to generate to-dos: " + (err.detail ?? "Unknown error"));
      return;
    }

    await loadPlannerToday();
  } catch (e) {
    alert("Failed to generate to-dos: " + e.message);
    if (regenBtn) { regenBtn.textContent = "↺ Regenerate"; regenBtn.disabled = false; }
  }
}

async function toggleSubtask(subtaskId, parentTaskId, completed) {
  // Optimistic update
  const task = _plannerTasks.find(t => t.id === parentTaskId);
  if (task?.breakdown) {
    const sub = task.breakdown.subtasks.find(s => s.id === subtaskId);
    if (sub) sub.completed = completed;
    const done = task.breakdown.subtasks.filter(s => s.completed).length;
    task.subtaskProgress = { done, total: task.breakdown.subtasks.length };
    renderPlannerTasks(getFilteredPlannerTasks());
  }
  await fetch(`/api/planner/subtask/${encodeURIComponent(subtaskId)}?completed=${completed}`, {
    method: "PATCH",
  });
}

// ── Session prompt modal ───────────────────────────────────────────────────────

let _currentPromptText = "";

function showSessionPrompt(taskId, chunkIndex) {
  const task  = _plannerTasks.find(t => t.id === taskId);
  if (!task) return;
  const chunk = (task.topicChunks || [])[chunkIndex];
  if (!chunk) return;
  const unit     = task.unit === "ANATOMY" ? "Anatomy & Biology" : task.unit;
  const fallback = `${chunk.dayLabel} — ${task.title.replace(/^(Study:|Review:|↩ Carry-over:)\s*/i, "")}`;
  _openPromptModal(_buildPrompt(unit, chunk.topics, fallback));
}

function showFullSessionPrompt(taskId) {
  const task  = _plannerTasks.find(t => t.id === taskId);
  if (!task) return;
  const unit   = task.unit === "ANATOMY" ? "Anatomy & Biology" : task.unit;
  const topics = (task.matchedTopics || []).map(m => m.topicName);
  const fallback = task.title.replace(/^(Study:|Review:|↩ Carry-over:)\s*/i, "");
  _openPromptModal(_buildPrompt(unit, topics, fallback));
}

function _openPromptModal(promptText) {
  _currentPromptText = promptText;
  document.getElementById("prompt-modal-text").textContent = promptText;
  document.getElementById("prompt-copy-btn").textContent = "Copy Prompt";
  document.getElementById("prompt-modal-backdrop").style.display = "flex";
}

function closePromptModal() {
  document.getElementById("prompt-modal-backdrop").style.display = "none";
}

async function copySessionPrompt() {
  await navigator.clipboard.writeText(_currentPromptText);
  const btn = document.getElementById("prompt-copy-btn");
  btn.textContent = "Copied!";
  setTimeout(() => { btn.textContent = "Copy Prompt"; }, 1800);
}

function renderPlannerContext(ctx) {
  const weakEl   = document.getElementById("planner-weak-list");
  const reviewEl = document.getElementById("planner-review-list");

  if (!ctx.weak_outcomes?.length) {
    weakEl.innerHTML = '<span class="text-muted">No flagged outcomes.</span>';
  } else {
    weakEl.innerHTML = ctx.weak_outcomes.slice(0, 8).map(o =>
      `<div class="planner-ctx-item">
        <span class="planner-ctx-name">${esc(o.name)}</span>
        <span class="planner-ctx-meta">${esc(o.subject_name)} · ${o.accuracy != null ? o.accuracy + "%" : "unquizzed"}</span>
      </div>`
    ).join("");
  }

  if (!ctx.due_for_review?.length) {
    reviewEl.innerHTML = '<span class="text-muted">Nothing overdue.</span>';
  } else {
    reviewEl.innerHTML = ctx.due_for_review.slice(0, 8).map(o =>
      `<div class="planner-ctx-item">
        <span class="planner-ctx-name">${esc(o.name)}</span>
        <span class="planner-ctx-meta">${esc(o.subject_name)}</span>
      </div>`
    ).join("");
  }
}

function togglePlannerContext() {
  const el  = document.getElementById("planner-context");
  const chv = document.getElementById("planner-context-chevron");
  const open = el.style.display === "none";
  el.style.display  = open ? "block" : "none";
  chv.style.transform = open ? "rotate(90deg)" : "";
}
