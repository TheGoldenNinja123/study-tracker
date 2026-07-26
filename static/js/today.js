// ── Study Planner ─────────────────────────────────────────────────────────────

// ── Today page ────────────────────────────────────────────────────────────────

const TODAY_TYPE_LABELS  = { subtask: "Assessment", study: "Study", carryover: "Carry-over", focus: "Session Focus" };
const TODAY_TYPE_COLOURS = { subtask: "#bf7b3a", study: "#7b8fb0", carryover: "#7b5cb8", focus: "#3a7abf" };

async function loadToday({ silent = false } = {}) {
  loadTodos();   // personal to-do card refreshes alongside the day plan
  const el = document.getElementById("today-list");
  if (!silent) el.innerHTML = `<div class="text-muted" style="padding:24px 0">Loading…</div>`;
  try {
    const fetches = [fetch("/api/today").then(r => r.json())];
    if (!_plannerTasks.length) fetches.push(api("/api/planner/today"));
    const [data, plannerData] = await Promise.all(fetches);
    if (plannerData) _plannerTasks = plannerData.tasks || [];
    renderTodayItems(data.items || []);
    const n = data.items?.length ?? 0;
    document.getElementById("today-sub").textContent =
      n ? `${n} item${n !== 1 ? "s" : ""} for today — ${data.date}` : `Nothing left to do today — ${data.date}`;
  } catch (e) {
    if (!silent) el.innerHTML = `<div class="text-muted">Could not load today's items.</div>`;
  }
}

function _isTodayItemDone(item) {
  if (item.type === "focus") return !!item.checked_off;
  if (item.type !== "study") return false;
  if (isPlannerDayDoneToday(item.id)) return true;
  // group task where all chunks are exhausted
  const chunks = item.topicChunks || [];
  const currentDay = item.scheduledDay != null
    ? Math.max(0, Math.min(item.scheduledDay, chunks.length - 1))
    : getPlannerDay(item.id);
  return item.scheduledDay == null && currentDay >= chunks.length;
}

function renderTodayItems(items) {
  const el = document.getElementById("today-list");
  // Filter out group study tasks whose all days are already done in localStorage
  const active = items.filter(item => {
    if (item.type !== "study" || item.scheduledDay != null) return true;
    return getPlannerDay(item.id) < (item.topicChunks || []).length;
  });
  if (!active.length) {
    el.innerHTML = `
      <div class="today-empty">
        <div style="font-size:32px;margin-bottom:12px">✓</div>
        <strong>All done for today!</strong>
        <div class="text-muted" style="margin-top:6px">Check back tomorrow.</div>
      </div>`;
    return;
  }
  const sorted = [...active].sort((a, b) => _isTodayItemDone(a) - _isTodayItemDone(b));
  el.innerHTML = sorted.map(item => todayItemCard(item)).join("");
}

function todayItemCard(item) {
  const colour  = TODAY_TYPE_COLOURS[item.type] || "#8c8c8c";
  const label   = TODAY_TYPE_LABELS[item.type]  || item.type;
  const unitColour = UNIT_COLOURS[item.unit] || "#8c8c8c";

  const dueBadge = item.daysUntil != null
    ? `<span class="today-due ${item.critical ? "today-due-crit" : ""}">
        ${item.daysUntil < 0 ? `${Math.abs(item.daysUntil)}d overdue`
        : item.daysUntil === 0 ? "Due today"
        : item.daysUntil === 1 ? "Due tomorrow"
        : `Due in ${item.daysUntil}d`}
      </span>` : "";

  const critBadge = item.critical
    ? `<span class="planner-badge planner-badge-crit">⚠ Critical</span>` : "";

  // ── Assessment subtask ──────────────────────────────────────────────────
  if (item.type === "subtask") {
    return `
    <div class="today-card" style="--today-colour:${colour}">
      <div class="today-card-accent"></div>
      <div class="today-card-body">
        <div class="today-card-header">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
            <span class="planner-badge" style="background:${colour}">${label}</span>
            ${critBadge}
            <span class="today-parent-label">↳ ${esc(item.parentTitle)}</span>
          </div>
          ${dueBadge}
        </div>
        <div class="planner-subtask-row" style="margin-top:8px">
          <label class="planner-subtask-check-label">
            <input type="checkbox" class="planner-subtask-cb"
              onchange="todayToggleSubtask('${esc(item.id)}','${esc(item.parentId)}',this.checked,this)">
            <span class="today-title">${esc(item.title)}</span>
          </label>
        </div>
        ${item.description ? `<div class="today-desc">${esc(item.description)}</div>` : ""}
      </div>
    </div>`;
  }

  // ── Study chunk ─────────────────────────────────────────────────────────
  if (item.type === "study") {
    const chunks = item.topicChunks || [];

    // Use the server-computed date-based day index when available;
    // fall back to localStorage-tracked day for group tasks and older tasks without startDate.
    const currentDay = (item.scheduledDay != null)
      ? Math.max(0, Math.min(item.scheduledDay, chunks.length - 1))
      : getPlannerDay(item.id);

    const doneToday  = isPlannerDayDoneToday(item.id);
    const { completedDay: doneDayIdx } = _getPlannerDayRecord(item.id);

    // Group tasks (no scheduledDay) — show "all done" when user has advanced past every chunk
    if (!doneToday && item.scheduledDay == null && currentDay >= chunks.length) {
      return `
      <div class="today-card today-card-done" style="--today-colour:${colour}">
        <div class="today-card-accent"></div>
        <div class="today-card-body">
          <div class="today-card-header">
            <span class="planner-badge" style="background:${colour}">${label}</span>
            <span class="today-done-label">✓ All ${chunks.length} days complete</span>
          </div>
          <div class="today-title" style="margin-top:8px;opacity:.5">${esc(item.title)}</div>
        </div>
      </div>`;
    }

    if (doneToday) {
      const progress = chunks.map((_, di) =>
        `<span class="planner-day-pip ${di <= doneDayIdx ? "done" : ""}"></span>`
      ).join("");
      return `
      <div class="today-card" style="--today-colour:${colour};opacity:0.4">
        <div class="today-card-accent"></div>
        <div class="today-card-body">
          <div class="today-card-header">
            <span class="planner-badge" style="background:${colour}">${label}</span>
          </div>
          <div class="today-title" style="margin-top:8px">${esc(item.title)}</div>
          <div class="planner-session-progress" style="margin-top:8px">
            <span class="planner-day-indicator">Day ${doneDayIdx + 1} of ${chunks.length}</span>
            <div class="planner-day-pips">${progress}</div>
          </div>
          <div class="today-actions">
            <span class="today-done-label" style="font-size:13px">✓ Day ${doneDayIdx + 1} marked complete</span>
            <button class="btn btn-ghost" style="font-size:12px;padding:2px 8px"
              onclick="undoMarkDayDone('${esc(item.id)}')">Undo</button>
          </div>
        </div>
      </div>`;
    }

    const chunk    = chunks[currentDay];
    const progress = chunks.map((_, di) =>
      `<span class="planner-day-pip ${di < currentDay ? "done" : di === currentDay ? "active" : ""}"></span>`
    ).join("");

    return `
    <div class="today-card" style="--today-colour:${colour}">
      <div class="today-card-accent"></div>
      <div class="today-card-body">
        <div class="today-card-header">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
            <span class="planner-badge" style="background:${colour}">${label}</span>
            ${critBadge}
          </div>
          ${dueBadge}
        </div>
        <div class="today-title" style="margin-top:8px">${esc(item.title)}</div>
        <div class="planner-session-progress" style="margin-top:8px">
          <span class="planner-day-indicator">Day ${currentDay + 1} of ${chunks.length}</span>
          <div class="planner-day-pips">${progress}</div>
        </div>
        ${chunk.sources?.length ? `<div class="planner-day-source" style="margin-top:6px">${chunk.sources.map(s => `<span class="planner-source-badge">${esc(s)}</span>`).join('')}</div>` : ''}
        <div class="planner-day-topics" style="margin-top:6px">
          ${chunk.topics.map(t => `<span class="planner-topic-pill planner-topic-tracked">${esc(t)}</span>`).join("")}
        </div>
        <div class="today-actions">
          <button class="btn btn-primary planner-tutor-btn"
            onclick="showSessionPrompt('${esc(item.id)}',${currentDay})">
            Start Session — Day ${currentDay + 1}
          </button>
          <button class="btn btn-ghost" onclick="todayMarkDayDone('${esc(item.id)}',this)">
            ✓ Done with Day ${currentDay + 1}
          </button>
        </div>
      </div>
    </div>`;
  }

  // ── Review item ─────────────────────────────────────────────────────────
  if (item.type === "review") {
    const priorityLabel = item.priority === "critical" ? "Critical gap"
      : item.priority === "quiz" ? "Quiz weakness" : "Low confidence";
    const nextLabel = item.nextReviewIn
      ? `<span class="today-sr-label">Next review in ${item.nextReviewIn}d after session</span>` : "";
    const doneToday = _getReviewsDoneToday().has(String(item.topicId));
    return `
    <div class="today-card" id="review-card-${item.topicId}" style="--today-colour:${colour};${doneToday ? "opacity:0.4;" : ""}">
      <div class="today-card-accent"></div>
      <div class="today-card-body">
        <div class="today-card-header">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
            <span class="planner-badge" style="background:${colour}">${label}</span>
            ${critBadge}
            <span class="today-parent-label">${esc(priorityLabel)}</span>
          </div>
          ${nextLabel}
        </div>
        <div class="today-title" style="margin-top:8px">${esc(item.topicName)}</div>
        <div class="today-desc">${esc(item.outcomeName)}</div>
        <div class="today-actions" style="margin-top:10px">
          <label class="today-review-check-label">
            <input type="checkbox" class="today-review-check" ${doneToday ? "checked disabled" : ""}
              onchange="markReviewDone(${item.topicId}, this)">
            <span>${doneToday ? "Session done ✓" : "Mark session done"}</span>
          </label>
          ${doneToday ? `<button class="btn btn-ghost undo-review-btn" style="font-size:12px;padding:2px 8px"
            onclick="unmarkReviewDone(${item.topicId})">Undo</button>` : ""}
        </div>
      </div>
    </div>`;
  }

  // ── Session Focus item ──────────────────────────────────────────────────
  if (item.type === "focus") {
    const accBadge = item.accuracy != null
      ? `<span class="acc-pill" style="font-size:11px">${item.accuracy}%</span>` : "";
    const cardId  = `focus-card-${item.topicId}-${item.unitId}`;
    const checked = item.checked_off;
    return `
    <div class="today-card" id="${cardId}" style="--today-colour:${colour};${checked ? "opacity:0.5;" : ""}">
      <div class="today-card-accent"></div>
      <div class="today-card-body">
        <div class="today-card-header">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
            <span class="planner-badge" style="background:${colour}">${label}</span>
            <span class="today-parent-label">${esc(item.unitName)}</span>
            ${accBadge}
          </div>
        </div>
        <div class="today-title" style="margin-top:8px">${esc(item.topicName)}</div>
        <div class="today-desc">${esc(item.outcomeName)} · ${esc(item.subjectName)}</div>
        <div class="today-actions" style="margin-top:10px">
          <label class="today-review-check-label">
            <input type="checkbox" class="today-review-check" ${checked ? "checked" : ""}
              onchange="toggleFocusCheck(${item.topicId}, ${item.unitId}, this)">
            <span>${checked ? "Done ✓" : "Mark done"}</span>
          </label>
          ${checked ? `<button class="btn btn-ghost" style="font-size:12px;padding:2px 8px"
            onclick="toggleFocusCheck(${item.topicId}, ${item.unitId}, null, true)">Undo</button>` : ""}
        </div>
      </div>
    </div>`;
  }

  // ── Carry-over ──────────────────────────────────────────────────────────
  return `
  <div class="today-card" style="--today-colour:${colour}">
    <div class="today-card-accent"></div>
    <div class="today-card-body">
      <div class="today-card-header">
        <span class="planner-badge" style="background:${colour}">${label}</span>
      </div>
      <div class="today-title" style="margin-top:8px">${esc(item.title)}</div>
      ${item.note ? `<div class="today-desc">${esc(item.note)}</div>` : ""}
    </div>
  </div>`;
}

function todayToggleSubtask(subtaskId, parentId, completed, checkbox) {
  // Optimistic: fade and sink card when checked
  const card = checkbox.closest(".today-card");
  if (completed) {
    card.style.opacity = "0.4";
    document.getElementById("today-list")?.append(card);
  }
  toggleSubtask(subtaskId, parentId, completed).then(() => {
    if (completed) setTimeout(() => loadToday(), 600);
  });
}

function todayMarkDayDone(taskId, btn) {
  btn.disabled = true;
  markPlannerDayDone(taskId);
  // Update the card in-place — localStorage is already set so navigation re-renders correctly
  const card = btn.closest(".today-card");
  if (card) {
    const { completedDay: doneDayIdx } = _getPlannerDayRecord(taskId);
    const task   = _plannerTasks.find(t => t.id === taskId);
    const chunks = task?.topicChunks || [];

    // Remove critical badge immediately — it no longer applies to a completed item
    card.querySelector(".planner-badge-crit")?.remove();

    // Last day done — fade the card out and remove it entirely
    if (doneDayIdx >= chunks.length - 1) {
      card.style.transition = "opacity 0.5s";
      card.style.opacity = "0";
      setTimeout(() => card.remove(), 550);
      return;
    }

    // More days remain — update in-place and sink to bottom
    const indicator = card.querySelector(".planner-day-indicator");
    if (indicator) indicator.textContent = `Day ${doneDayIdx + 1} of ${chunks.length}`;
    const pips = card.querySelectorAll(".planner-day-pip");
    pips.forEach((pip, i) => {
      pip.className = `planner-day-pip${i <= doneDayIdx ? " done" : ""}`;
    });
    const actions = card.querySelector(".today-actions");
    if (actions) {
      const safeId = taskId.replace(/\\/g, "\\\\").replace(/'/g, "\\'");
      actions.innerHTML = `
        <span class="today-done-label" style="font-size:13px">✓ Day ${doneDayIdx + 1} marked complete</span>
        <button class="btn btn-ghost" style="font-size:12px;padding:2px 8px"
          onclick="undoMarkDayDone('${safeId}')">Undo</button>`;
    }
    const topics = card.querySelector(".planner-day-topics");
    if (topics) topics.remove();
    card.style.transition = "opacity 0.4s";
    card.style.opacity = "0.4";
    setTimeout(() => document.getElementById("today-list")?.append(card), 420);
  }
}

async function markReviewDone(topicId, checkbox) {
  checkbox.disabled = true;
  _setReviewDoneToday(topicId, true);
  const card = document.getElementById(`review-card-${topicId}`);
  const label = checkbox.closest(".today-review-check-label");
  if (label) {
    const span = label.querySelector("span");
    if (span) span.textContent = "Session done ✓";
  }
  const actions = card?.querySelector(".today-actions");
  if (actions && !actions.querySelector(".undo-review-btn")) {
    actions.insertAdjacentHTML("beforeend",
      `<button class="btn btn-ghost undo-review-btn" style="font-size:12px;padding:2px 8px"
        onclick="unmarkReviewDone(${topicId})">Undo</button>`);
  }
  if (card) {
    card.style.transition = "opacity 0.4s";
    card.style.opacity = "0.4";
  }
  await fetch(`/api/today/review/${topicId}/done`, { method: "POST" });
}

function unmarkReviewDone(topicId) {
  _setReviewDoneToday(topicId, false);
  const card = document.getElementById(`review-card-${topicId}`);
  if (card) {
    card.style.transition = "opacity 0.3s";
    card.style.opacity = "1";
    const checkbox = card.querySelector(".today-review-check");
    if (checkbox) { checkbox.checked = false; checkbox.disabled = false; }
    const span = card.querySelector(".today-review-check-label span");
    if (span) span.textContent = "Mark session done";
    card.querySelector(".undo-review-btn")?.remove();
  }
}

async function toggleFocusCheck(topicId, unitId, checkbox, forceUncheck = false) {
  const checked = forceUncheck ? false : (checkbox ? checkbox.checked : false);
  const cardId  = `focus-card-${topicId}-${unitId}`;
  const card    = document.getElementById(cardId);

  // Optimistic UI
  if (card) {
    card.style.opacity = checked ? "0.5" : "1";
    if (checked) document.getElementById("today-list")?.append(card);
  }

  try {
    await api("/api/daily-focus/check", {
      method: "POST",
      body: { unit_id: unitId, minor_topic_id: topicId, checked }
    });
    // Reload silently to sync server state (undo re-sorts correctly)
    setTimeout(() => loadToday({ silent: true }), 400);
  } catch (e) {
    // Revert
    if (card) card.style.opacity = "1";
    if (checkbox) checkbox.checked = !checked;
  }
}

async function showReviewPrompt(topicName, outcomeName, subjectName, topicId) {
  const prompt = `I need to review "${topicName}" from my ${subjectName} studies.

Learning outcome: ${outcomeName}

My confidence in this topic is low. Please run a Socratic tutor session focused on:
1. Mechanism understanding — how and why it works
2. Structural knowledge — the components and their relationships
3. Clinical/applied relevance where applicable

Begin with Phase 1 of the study system.`;
  _openPromptModal(prompt);
  // Mark as reviewed today so it won't surface again until tomorrow
  if (topicId) {
    await fetch(`/api/today/review/${topicId}/done`, { method: "POST" });
  }
}

let _plannerTasks     = [];

function getFilteredPlannerTasks() {
  const unit = getActiveUnit();
  return unit?.planner_key
    ? _plannerTasks.filter(t => t.type !== 'deadline' && (t.unit === unit.planner_key || t.unit === 'UNKNOWN' || !t.unit))
    : _plannerTasks.filter(t => t.type !== 'deadline');
}

async function loadPlanner() {
  document.getElementById("planner-tasks").innerHTML =
    '<div class="empty"><strong>Loading…</strong></div>';
  document.getElementById("planner-meta").textContent = "";

  const [data, ctx] = await Promise.all([
    api("/api/planner/today"),
    api("/api/planner/tracker-context"),
  ]);

  _plannerTasks = data.tasks || [];
  const filteredTasks = getFilteredPlannerTasks();

  renderPlannerMeta(data);
  renderPlannerTasks(filteredTasks);
  renderPlannerContext(ctx);
}

function renderPlannerMeta(data) {
  const el = document.getElementById("planner-meta");
  if (!data.date) {
    el.innerHTML = '<span class="text-muted">No plan generated yet.</span>';
    return;
  }
  const staleTag = data.stale
    ? ' <span class="planner-badge planner-badge-warn">Previous day\'s plan — click Refresh Plan</span>'
    : '';
  const critical = _plannerTasks.filter(t => t.critical).length;
  el.innerHTML =
    `<span class="text-muted">${data.date}</span>${staleTag}` +
    (critical ? ` <span class="planner-badge planner-badge-crit">⚠ ${critical} critical</span>` : "");
}

const UNIT_COLOURS = { MHHS1003: "#7b8fb0", ANATOMY: "#c27b5a", UNKNOWN: "#8c8c8c" };
const TYPE_LABELS  = { carryover: "Carry-over", review: "Review", deadline: "Deadline", lecture: "Study", group: "Group" };
const TYPE_COLOURS = { carryover: "#7b5cb8", review: "#b05555", deadline: "#bf7b3a", lecture: "#7b8fb0", group: "#3a8a5a" };

function renderPlannerTasks(tasks) {
  // Deadlines belong to the Deadlines page only — never render in Study Planner
  tasks = tasks.filter(t => t.type !== 'deadline');
  const el = document.getElementById("planner-tasks");
  if (!tasks.length) {
    el.innerHTML = `
      <div class="empty" style="padding:40px 0">
        <strong>No tasks yet.</strong><br>
        <span class="text-muted">Drop a PDF into <code>lectures/MHHS1003/</code> or add deadlines to Google Calendar,
        then run:<br><code>cd ~/study-planner && node planner/generate.js</code></span>
      </div>`;
    return;
  }
  const isTaskComplete = t => {
    if (t.type === 'deadline') {
      const prog = t.subtaskProgress;
      return prog && prog.total > 0 && prog.done === prog.total;
    }
    if (t.type === 'lecture' || t.type === 'group') {
      const chunks = t.topicChunks || [];
      return chunks.length > 0 && getPlannerDay(t.id) >= chunks.length;
    }
    return false;
  };
  const sorted = [...tasks].sort((a, b) => Number(isTaskComplete(a)) - Number(isTaskComplete(b)));
  el.innerHTML = sorted.map((t, i) => plannerTaskCard(t, i)).join("");
}

function plannerTaskCard(task, i) {
  const unitColour = UNIT_COLOURS[task.unit] || "#8c8c8c";
  const typeColour = TYPE_COLOURS[task.type] || "#8c8c8c";
  const typeLabel  = TYPE_LABELS[task.type]  || task.type;

  const critBadge = task.critical
    ? `<span class="planner-badge planner-badge-crit">⚠ Critical</span>` : "";
  const trackerBadge = task.tracker_flagged
    ? `<span class="planner-badge planner-badge-warn" title="Also flagged as weak in your tracker">Tracker weak</span>` : "";
  const dueBadge = task.daysUntil != null
    ? `<span class="planner-due ${task.critical ? "planner-due-crit" : ""}">Due ${
        task.daysUntil === 0 ? "today" : task.daysUntil === 1 ? "tomorrow" : `in ${task.daysUntil}d`}</span>`
    : "";

  const dots = Array.from({length: 5}, (_, di) =>
    `<span class="planner-dot ${di < task.difficulty ? "on" : "off"}"
      style="${di < task.difficulty ? `background:${unitColour}` : ""}"></span>`
  ).join("");

  const timeLabel = task.estimatedDays
    ? `<span class="planner-due">📅 ${task.estimatedDays} day${task.estimatedDays !== 1 ? 's' : ''}</span>`
    : '';

  // Source PDFs label for group tasks — numbered in sequence order
  const sourcesSection = (task.type === 'group' && task.sourceLabels?.length)
    ? `<div class="planner-sources-section">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:4px">
          <span class="text-muted" style="font-size:11px;text-transform:uppercase;letter-spacing:.06em">Study sequence</span>
          <button class="btn btn-ghost" style="font-size:11px;padding:2px 8px"
            onclick="event.stopPropagation();openSequenceModal('${esc(task.id)}')">⇅ Reorder PDFs</button>
        </div>
        <div class="planner-topics-list" style="margin-top:4px">
          ${task.sourceLabels.map((l, si) => `<span class="planner-topic-pill" style="border-color:var(--planner-unit)"><span style="opacity:.5;margin-right:4px">${si + 1}.</span>${esc(l)}</span>`).join("")}
        </div>
      </div>` : "";

  // Only show minor topics that exactly match the tracker system
  const matchedTopics = task.matchedTopics || [];
  const topicsLabel = task.type === 'group' ? `Minor topics (${matchedTopics.length})` : "Minor topics in this PDF";
  const _topicPill = m => `<span class="planner-topic-pill planner-topic-tracked" title="${esc(m.outcomeName)}">
          ${esc(m.topicName)}${_plannerEditMode ? `<button class="planner-topic-remove" onclick="removePlannerTopic('${esc(task.id)}','${esc(m.topicName)}')">×</button>` : ""}
        </span>`;

  let topicsList;
  if (task.type === 'group') {
    // Group topics by source PDF, preserving sourceOrder
    const groups = [];
    const groupMap = new Map();
    for (const m of matchedTopics) {
      const src = m.sourceLabel || '';
      if (!groupMap.has(src)) {
        const g = { label: src, idx: groups.length, topics: [] };
        groupMap.set(src, g);
        groups.push(g);
      }
      groupMap.get(src).topics.push(m);
    }
    topicsList = groups.map(g => `
      <div class="planner-topics-source-group">
        ${g.label ? `<div class="planner-source-group-label"><span class="planner-source-idx">${g.idx + 1}.</span> ${esc(g.label)}</div>` : ''}
        <div class="planner-topics-list">${g.topics.map(_topicPill).join('')}</div>
      </div>`).join('');
  } else {
    topicsList = `<div class="planner-topics-list">${matchedTopics.map(_topicPill).join('')}</div>`;
  }

  const topicsSection = matchedTopics.length
    ? task.type === 'group'
      ? `<details class="planner-topics-section planner-topics-collapsible">
          <summary class="planner-topics-label planner-topics-summary">${topicsLabel}</summary>
          ${topicsList}
        </details>`
      : `<div class="planner-topics-section">
          <div class="planner-topics-label">${topicsLabel}</div>
          ${topicsList}
        </div>`
    : "";

  // Day-aware session UI
  const topicChunks = task.topicChunks || [];
  let sessionSection;
  if (topicChunks.length) {
    const currentDay = getPlannerDay(task.id);
    const allDone    = currentDay >= topicChunks.length;

    if (allDone) {
      const lastDay = topicChunks.length;
      sessionSection = `
        <div class="planner-session-row">
          <span class="planner-day-complete">✓ All ${lastDay} day${lastDay !== 1 ? 's' : ''} complete</span>
          <button class="btn btn-ghost" style="font-size:12px;padding:4px 10px"
            onclick="resetPlannerDay('${esc(task.id)}')">Reset</button>
        </div>`;
    } else {
      const chunk = topicChunks[currentDay];
      const progress = topicChunks.map((_, di) =>
        `<span class="planner-day-pip ${di < currentDay ? 'done' : di === currentDay ? 'active' : ''}"></span>`
      ).join("");
      const chunkSources = chunk.sources?.length
        ? `<div class="planner-day-source">${chunk.sources.map(s => `<span class="planner-source-badge">${esc(s)}</span>`).join('')}</div>`
        : '';
      sessionSection = `
        <div class="planner-session-progress">
          <span class="planner-day-indicator">Day ${currentDay + 1} of ${topicChunks.length}</span>
          <div class="planner-day-pips">${progress}</div>
        </div>
        ${chunkSources}
        <div class="planner-day-topics">
          ${chunk.topics.map(t => `<span class="planner-topic-pill planner-topic-tracked">${esc(t)}</span>`).join("")}
        </div>
        <div class="planner-session-row">
          <button class="btn btn-primary planner-tutor-btn"
            onclick="showSessionPrompt('${esc(task.id)}', ${currentDay})">
            Start Session — Day ${currentDay + 1}
          </button>
          <button class="btn btn-ghost" onclick="markPlannerDayDone('${esc(task.id)}')">
            ✓ Done with Day ${currentDay + 1}
          </button>
        </div>`;
    }
  } else if (task.chunk) {
    sessionSection = `
      <div class="planner-session-row">
        <button class="btn btn-primary planner-tutor-btn"
          onclick="showFullSessionPrompt('${esc(task.id)}')">Start Tutor Session</button>
      </div>`;
  } else {
    sessionSection = `
      <div class="planner-session-row">
        <span class="btn btn-ghost" style="opacity:.4;cursor:default">No PDF chunk</span>
      </div>`;
  }

  // Deadline: collapsible to-do list inside the card
  const breakdownSection = task.type === 'deadline' ? (() => {
    const prog     = task.subtaskProgress;
    const subtasks = task.breakdown?.subtasks ?? [];

    if (!subtasks.length) {
      return `
        <div class="planner-breakdown-section">
          <button class="btn btn-ghost planner-breakdown-btn" onclick="openBreakdownModal('${esc(task.id)}')">
            + Add breakdown
          </button>
          <button class="btn btn-ghost planner-breakdown-btn" onclick="openRegenPdfPicker('${esc(task.id)}')">
            ↑ Generate from PDF
          </button>
        </div>`;
    }

    const pct      = prog ? Math.round((prog.done / prog.total) * 100) : 0;
    const allDone  = prog && prog.done === prog.total;
    const todoRows = [...subtasks].sort((a, b) => a.completed - b.completed).map(s => {
      const due = s.dueDate
        ? (() => { const diff = calendarDayDiff(s.dueDate);
            return diff === 0 ? "today" : diff === 1 ? "tomorrow" : diff < 0 ? `${Math.abs(diff)}d overdue` : `in ${diff}d`; })()
        : null;
      return `
        <li class="planner-todo-item ${s.completed ? 'planner-todo-done' : ''}">
          <label class="planner-subtask-check-label">
            <input type="checkbox" class="planner-subtask-cb" ${s.completed ? "checked" : ""}
              onchange="toggleSubtask('${esc(s.id)}','${esc(task.id)}',this.checked)">
            <span class="planner-todo-title">${esc(s.title)}</span>
          </label>
          ${due ? `<span class="planner-todo-due ${due.includes('overdue') ? 'planner-todo-overdue' : ''}">${due}</span>` : ""}
        </li>`;
    }).join("");

    return `
      <div class="planner-breakdown-section">
        <details class="planner-todo-details">
          <summary class="planner-breakdown-bar-row planner-todo-summary">
            <div style="flex:1">
              <div class="planner-breakdown-label" style="margin-bottom:5px">${prog.done}/${prog.total} to-dos complete</div>
              <div class="planner-breakdown-bar"><div class="planner-breakdown-fill" style="width:${pct}%"></div></div>
            </div>
            <button class="btn btn-ghost" style="font-size:11px;padding:2px 8px;flex-shrink:0"
              onclick="event.preventDefault();openBreakdownModal('${esc(task.id)}',true)">Edit</button>
            <button class="btn btn-ghost" style="font-size:11px;padding:2px 8px;flex-shrink:0"
              onclick="event.preventDefault();openRegenPdfPicker('${esc(task.id)}')">↺ Regenerate</button>
          </summary>
          <ul class="planner-todo-list">${todoRows}</ul>
        </details>
      </div>`;
  })() : "";

  const noHeadings = !task.headings?.length && task.type === "lecture";
  const extractBtn = noHeadings
    ? `<button id="extract-btn-${esc(task.id)}" class="planner-extract-btn"
        onclick="extractTaskHeadings('${esc(task.id)}')">Extract headings</button>`
    : "";

  // Deadline tasks: always show an edit button (rendered in Deadlines page, not Study Planner edit mode)
  // Study planner tasks: show edit/remove controls only when _plannerEditMode is active
  let editControls = "";
  if (task.type === 'deadline') {
    editControls = `<div class="planner-edit-controls">
        <button class="planner-edit-btn" title="Edit deadline"
          onclick="openEditTaskModal('${esc(task.id)}')">✎ Edit</button>
      </div>`;
  } else if (_plannerEditMode) {
    editControls = task.type === 'group'
      ? `<div class="planner-edit-controls">
          <button class="planner-delete-btn" title="Ungroup PDFs"
            onclick="deletePlannerGroup('${esc(task.id)}')">✕ Ungroup</button>
        </div>`
      : `<div class="planner-edit-controls">
          <button class="planner-edit-btn" title="Edit task"
            onclick="openEditTaskModal('${esc(task.id)}')">✎ Edit</button>
          <button class="planner-delete-btn" title="Remove from today"
            onclick="deletePlannerTask('${esc(task.id)}')">✕ Remove</button>
        </div>`;
  }

  const collapsed = !!_plannerCollapsed[task.id];
  return `
  <div class="planner-card ${_plannerEditMode ? 'planner-card-editing' : ''}" data-task-id="${esc(task.id)}" style="--planner-unit:${unitColour}">
    <div class="planner-card-accent"></div>
    <div class="planner-card-body">
      <div style="cursor:pointer" onclick="togglePlannerCard('${esc(task.id)}')">
        <div class="planner-card-header">
          <div class="planner-badges">
            <span class="planner-badge" style="background:${typeColour}">${typeLabel}</span>
            ${critBadge}${trackerBadge}
          </div>
          <div style="display:flex;align-items:center;gap:8px" onclick="event.stopPropagation()">
            <span class="planner-unit-label" style="color:${unitColour}">${esc(task.unit)}</span>
            ${editControls}
            <button class="planner-collapse-btn btn btn-ghost"
              style="font-size:11px;padding:2px 7px;line-height:1"
              onclick="togglePlannerCard('${esc(task.id)}')">${collapsed ? "▶" : "▼"}</button>
          </div>
        </div>
        <div class="planner-card-title">${esc(task.title)}</div>
        ${task.type === 'deadline' ? `<div style="margin-top:4px">${dueBadge}</div>` : ''}
      </div>
      <div class="planner-card-content" ${collapsed ? 'style="display:none"' : ''}>
        ${task.type !== 'deadline' ? `<div class="planner-card-desc">${esc(task.description)}</div>` : ''}
        <div class="planner-card-meta">
          <div class="planner-difficulty">
            <span class="text-muted" style="font-size:11px;text-transform:uppercase;letter-spacing:.06em">Difficulty</span>
            <div class="planner-dots">${dots}</div>
          </div>
          ${task.type !== 'deadline' ? dueBadge : ''}
          ${timeLabel}
        </div>
        ${sourcesSection}
        ${topicsSection}
        ${extractBtn}
        ${breakdownSection}
        ${sessionSection}
      </div>
    </div>
  </div>`;
}

function _buildPrompt(unit, topics, fallbackTitle) {
  if (topics.length) {
    const list = topics.map(t => `- ${t}`).join("\n");
    return `I'm starting a Socratic study session for ${unit}.\n\nMinor topics to cover today (in order):\n${list}\n\nI'll upload my lecture notes. Please begin the Socratic tutor session using my study system. Start with Phase 1.`;
  }
  return `I'm starting a Socratic study session on ${fallbackTitle} for ${unit}.\n\nI'll upload my lecture notes. Please begin the Socratic tutor session using my study system. Start with Phase 1.`;
}

function buildTutorUrl(task) {
  const unit    = task.unit === "ANATOMY" ? "Anatomy & Biology" : task.unit;
  const topics  = (task.matchedTopics || []).map(m => m.topicName);
  const fallback = task.title.replace(/^(Study:|Review:|↩ Carry-over:)\s*/i, "");
  return `https://claude.ai/new?q=${encodeURIComponent(_buildPrompt(unit, topics, fallback))}`;
}

function buildDayUrl(task, chunk) {
  const unit   = task.unit === "ANATOMY" ? "Anatomy & Biology" : task.unit;
  const topics = chunk.topics || [];
  const fallback = `${chunk.dayLabel} — ${task.title.replace(/^(Study:|Review:|↩ Carry-over:)\s*/i, "")}`;
  return `https://claude.ai/new?q=${encodeURIComponent(_buildPrompt(unit, topics, fallback))}`;
}

// ── Day progress (persisted in localStorage) ──────────────────────────────────

function _getPlannerDayRecord(taskId) {
  const raw = localStorage.getItem(`planner_day_${taskId}`);
  if (!raw) return { completedDay: -1, completedDate: null };
  try {
    const parsed = JSON.parse(raw);
    if (parsed !== null && typeof parsed === "object") return parsed;
    // Legacy plain integer: value = next-day index (0 = nothing done, 1 = day 1 done, …)
    const n = parseInt(parsed);
    if (isNaN(n) || n === 0) return { completedDay: -1, completedDate: null };
    return { completedDay: n - 1, completedDate: null };
  } catch {
    const n = parseInt(raw);
    if (isNaN(n) || n === 0) return { completedDay: -1, completedDate: null };
    return { completedDay: n - 1, completedDate: null };
  }
}

function getPlannerDay(taskId) {
  const { completedDay } = _getPlannerDayRecord(taskId);
  if (completedDay < 0) return 0;
  // Always advance so Study Planner immediately shows next day
  return completedDay + 1;
}

function isPlannerDayDoneToday(taskId) {
  const today = todayAEST();
  return _getPlannerDayRecord(taskId).completedDate === today;
}

function markPlannerDayDone(taskId) {
  const task   = _plannerTasks.find(t => t.id === taskId);
  const chunks = task?.topicChunks || [];
  // currentDay is the day being worked on; store it as completedDay
  const currentDay   = getPlannerDay(taskId);
  const completedDay = Math.min(currentDay, chunks.length - 1);
  const today  = todayAEST();
  localStorage.setItem(`planner_day_${taskId}`, JSON.stringify({ completedDay, completedDate: today }));
  renderPlannerTasks(getFilteredPlannerTasks());
}

function resetPlannerDay(taskId) {
  localStorage.removeItem(`planner_day_${taskId}`);
  renderPlannerTasks(getFilteredPlannerTasks());
}

async function undoMarkDayDone(taskId) {
  const { completedDay } = _getPlannerDayRecord(taskId);
  if (completedDay <= 0) {
    localStorage.removeItem(`planner_day_${taskId}`);
  } else {
    localStorage.setItem(`planner_day_${taskId}`, JSON.stringify({ completedDay: completedDay - 1, completedDate: null }));
  }
  await loadToday({ silent: true });
}

// ── Review done persistence ───────────────────────────────────────────────────

function _getReviewsDoneToday() {
  const today = todayAEST();
  try { return new Set(JSON.parse(localStorage.getItem(`reviews_done_${today}`) || "[]")); }
  catch { return new Set(); }
}

function _setReviewDoneToday(topicId, isDone) {
  const today = todayAEST();
  const done = _getReviewsDoneToday();
  if (isDone) done.add(String(topicId));
  else done.delete(String(topicId));
  localStorage.setItem(`reviews_done_${today}`, JSON.stringify([...done]));
}

async function removePlannerTopic(taskId, topicName) {
  await fetch(`/api/planner/task/${encodeURIComponent(taskId)}/topic?topic_name=${encodeURIComponent(topicName)}`, { method: "DELETE" });
  const task = _plannerTasks.find(t => t.id === taskId);
  if (task) {
    task.matchedTopics = (task.matchedTopics || []).filter(m => m.topicName !== topicName);
    const topics = task.matchedTopics;
    const days = task.estimatedDays || topics.length || 1;
    if (topics.length <= days) {
      task.topicChunks = topics.map((t, i) => ({ index: i, dayLabel: `Day ${i + 1}`, topics: [t.topicName] }));
    } else {
      const perDay = Math.ceil(topics.length / days);
      task.topicChunks = [];
      for (let d = 0; d < days; d++) {
        const sl = topics.slice(d * perDay, (d + 1) * perDay);
        if (sl.length) task.topicChunks.push({ index: d, dayLabel: `Day ${d + 1}`, topics: sl.map(t => t.topicName) });
      }
    }
    if (getPlannerDay(taskId) >= task.topicChunks.length) resetPlannerDay(taskId);
  }
  renderPlannerTasks(getFilteredPlannerTasks());
}
