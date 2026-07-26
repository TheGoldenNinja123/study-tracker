// ── Planner Edit Mode ─────────────────────────────────────────────────────────

let _plannerEditMode = false;
let _plannerCollapsed = JSON.parse(localStorage.getItem("plannerCollapsed") || "{}");

function _savePlannerCollapsed() {
  localStorage.setItem("plannerCollapsed", JSON.stringify(_plannerCollapsed));
}

function togglePlannerCard(taskId) {
  _plannerCollapsed[taskId] = !_plannerCollapsed[taskId];
  _savePlannerCollapsed();
  const collapsed = _plannerCollapsed[taskId];
  const card = document.querySelector(`.planner-card[data-task-id="${CSS.escape(taskId)}"]`);
  if (!card) return;
  card.querySelector(".planner-card-content").style.display = collapsed ? "none" : "";
  card.querySelector(".planner-collapse-btn").textContent = collapsed ? "▶" : "▼";
}

function togglePlannerEditMode() {
  _plannerEditMode = !_plannerEditMode;
  const btn = document.getElementById("planner-edit-toggle");
  btn.textContent = _plannerEditMode ? "Done Editing" : "Edit Tasks";
  btn.classList.toggle("btn-primary", _plannerEditMode);
  btn.classList.toggle("btn-ghost",  !_plannerEditMode);
  renderPlannerTasks(getFilteredPlannerTasks());
}

async function deletePlannerTask(taskId) {
  await fetch(`/api/planner/task/${encodeURIComponent(taskId)}`, { method: "DELETE" });
  _plannerTasks = _plannerTasks.filter(t => t.id !== taskId);
  renderPlannerTasks(getFilteredPlannerTasks());
}

async function confirmDeleteTask() {
  const id   = document.getElementById("edit-task-id").value;
  const task = _plannerTasks.find(t => t.id === id);
  if (!task) return;
  const isPdf = task.type === "lecture" && task.filePath;
  const msg = isPdf
    ? `Delete "${task.title}" and remove its PDF from disk? This cannot be undone.`
    : `Delete "${task.title}"? This cannot be undone.`;
  if (!confirm(msg)) return;
  const endpoint = isPdf
    ? `/api/planner/task/${encodeURIComponent(id)}/permanent`
    : `/api/planner/task/${encodeURIComponent(id)}`;
  await fetch(endpoint, { method: "DELETE" });
  closeEditTaskModal();
  _plannerTasks = _plannerTasks.filter(t => t.id !== id);
  renderPlannerTasks(getFilteredPlannerTasks());
}

function openEditTaskModal(taskId) {
  const task = _plannerTasks.find(t => t.id === taskId);
  if (!task) return;
  document.getElementById("edit-task-id").value            = taskId;
  document.getElementById("edit-task-title").value         = task.title;
  document.getElementById("edit-task-desc").value          = task.description || "";
  document.getElementById("edit-task-days").value          = task.estimatedDays || "";
  document.getElementById("edit-task-status").textContent  = "";
  document.getElementById("edit-task-backdrop").style.display = "flex";
}

function closeEditTaskModal() {
  document.getElementById("edit-task-backdrop").style.display = "none";
}

async function saveEditTask() {
  const id    = document.getElementById("edit-task-id").value;
  const title = document.getElementById("edit-task-title").value.trim();
  const desc  = document.getElementById("edit-task-desc").value.trim();
  const days  = parseInt(document.getElementById("edit-task-days").value) || null;
  const statusEl = document.getElementById("edit-task-status");

  if (!title) { statusEl.textContent = "Title cannot be empty."; return; }

  statusEl.textContent = "Saving…";
  try {
    await api(`/api/planner/task/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: { title, description: desc, estimatedDays: days },
    });
    const task = _plannerTasks.find(t => t.id === id);
    if (task) { task.title = title; task.description = desc; task.estimatedDays = days; }
    renderPlannerTasks(getFilteredPlannerTasks());
      closeEditTaskModal();
  } catch (e) {
    statusEl.textContent = "Error: " + e.message;
  }
}

async function extractTaskHeadings(taskId) {
  const task = _plannerTasks.find(t => t.id === taskId);
  if (!task) return;
  const btn = document.getElementById(`extract-btn-${taskId}`);
  if (btn) { btn.textContent = "Extracting…"; btn.disabled = true; }

  const filename = task.filePath?.split("/").pop();
  if (!filename) { if (btn) { btn.textContent = "No file path"; btn.disabled = false; } return; }

  try {
    const data = await api(`/api/planner/extract-headings/${task.unit}/${encodeURIComponent(filename)}`, { method: "POST" });
    task.matchedTopics     = data.matchedTopics     || [];
    task.unmatchedHeadings = data.unmatchedHeadings || [];
    task.headings          = data.headings          || [];
    renderPlannerTasks(getFilteredPlannerTasks());
  } catch (e) {
    if (btn) { btn.textContent = "Failed"; btn.disabled = false; }
  }
}

// ── PDF Group Modal ───────────────────────────────────────────────────────────

function openGroupModal() {
  const activeUnit = getActiveUnit();
  const pk = activeUnit?.planner_key;
  // Only show lectures belonging to the active unit (or untagged ones if no planner_key set)
  const lectures = _plannerTasks.filter(t => {
    if (t.type !== 'lecture') return false;
    if (!pk) return true;
    return t.unit === pk || t.unit === 'UNKNOWN' || !t.unit;
  });
  const listEl = document.getElementById('group-lecture-list');
  if (!lectures.length) {
    listEl.innerHTML = '<span class="text-muted">No lecture tasks available for this unit. Upload PDFs first.</span>';
  } else {
    listEl.innerHTML = lectures.map(t =>
      `<label class="heading-check-row">
        <input type="checkbox" class="group-lecture-cb" value="${esc(t.id)}">
        <span>${esc(t.title.replace(/^Study:\s*/i, ''))}</span>
      </label>`
    ).join('');
  }
  document.getElementById('group-name').value = '';
  document.getElementById('group-study-days').value = '';
  document.getElementById('group-status').textContent = '';
  document.getElementById('group-modal-backdrop').style.display = 'flex';
}

function closeGroupModal(e) {
  if (e && e.target !== document.getElementById('group-modal-backdrop')) return;
  document.getElementById('group-modal-backdrop').style.display = 'none';
}

async function saveGroup() {
  const name       = document.getElementById('group-name').value.trim();
  const days       = parseInt(document.getElementById('group-study-days').value) || null;
  const lectureIds = [...document.querySelectorAll('.group-lecture-cb:checked')].map(cb => cb.value);
  const statusEl   = document.getElementById('group-status');

  const startWhen = document.getElementById('group-start-when').value || 'tomorrow';

  if (!name)              { statusEl.textContent = 'Enter a group name.'; return; }
  if (!lectureIds.length) { statusEl.textContent = 'Select at least one PDF.'; return; }
  if (!days)              { statusEl.textContent = 'Select the number of days.'; return; }

  statusEl.textContent = 'Creating group…';
  const unitKey = getActiveUnit()?.planner_key || '';
  try {
    await api('/api/planner/groups', {
      method: 'POST',
      body: { name, lectureIds, estimatedDays: days, startWhen, unitKey },
    });
    closeGroupModal();
    await loadPlanner();
  } catch (e) {
    statusEl.textContent = 'Error: ' + e.message;
  }
}

async function deletePlannerGroup(groupId) {
  await fetch(`/api/planner/groups/${encodeURIComponent(groupId)}`, { method: 'DELETE' });
  await loadPlanner();
}

async function refreshPlan() {
  const btn = document.querySelector('[onclick="refreshPlan()"]');
  if (btn) { btn.textContent = 'Refreshing…'; btn.disabled = true; }
  try {
    await api('/api/planner/refresh', { method: 'POST' });
    await loadPlanner();
  } finally {
    if (btn) { btn.textContent = 'Refresh Plan'; btn.disabled = false; }
  }
}

// ── Group Sequence Modal ──────────────────────────────────────────────────────

let _seqGroupId  = null;
let _seqItems    = [];   // [{taskId, label}] in current drag order
let _seqDragIdx  = null;

function openSequenceModal(groupId) {
  const task = _plannerTasks.find(t => t.id === groupId);
  if (!task) return;
  _seqGroupId = groupId;
  // Build item list from task.sources (already in sourceOrder from backend)
  _seqItems = (task.sources || []).map(s => ({ taskId: s.task_id, label: s.title }));
  document.getElementById('seq-status').textContent = '';
  renderSeqList();
  document.getElementById('seq-modal-backdrop').style.display = 'flex';
}

function closeSequenceModal() {
  document.getElementById('seq-modal-backdrop').style.display = 'none';
  _seqGroupId = null;
}

function renderSeqList() {
  document.getElementById('seq-list').innerHTML = _seqItems.map((item, i) => `
    <div class="seq-item" draggable="true" data-idx="${i}"
      ondragstart="seqDragStart(${i})"
      ondragover="seqDragOver(event,${i})"
      ondrop="seqDrop(event,${i})"
      ondragend="seqDragEnd()">
      <span class="seq-handle">⠿</span>
      <span class="seq-num">${i + 1}</span>
      <span class="seq-label">${esc(item.label)}</span>
    </div>`).join('');
}

function seqDragStart(idx) {
  _seqDragIdx = idx;
}

function seqDragOver(e, idx) {
  e.preventDefault();
  document.querySelectorAll('.seq-item').forEach((el, i) =>
    el.classList.toggle('seq-drag-over', i === idx && i !== _seqDragIdx)
  );
}

function seqDrop(e, targetIdx) {
  e.preventDefault();
  document.querySelectorAll('.seq-item').forEach(el => el.classList.remove('seq-drag-over'));
  if (_seqDragIdx === null || _seqDragIdx === targetIdx) return;
  const moved = _seqItems.splice(_seqDragIdx, 1)[0];
  _seqItems.splice(targetIdx, 0, moved);
  _seqDragIdx = null;
  renderSeqList();
}

function seqDragEnd() {
  _seqDragIdx = null;
  document.querySelectorAll('.seq-item').forEach(el => el.classList.remove('seq-drag-over'));
}

async function saveGroupSequence() {
  const statusEl = document.getElementById('seq-status');
  statusEl.textContent = 'Saving…';
  const sourceOrder = _seqItems.map(s => s.taskId);
  try {
    await api(`/api/planner/groups/${encodeURIComponent(_seqGroupId)}/sequence`, {
      method: 'PATCH',
      body:   { sourceOrder },
    });
    // Update local task so the card re-renders immediately with new order
    const task = _plannerTasks.find(t => t.id === _seqGroupId);
    if (task) {
      task.sources     = _seqItems.map(s => ({ ...(task.sources.find(src => src.task_id === s.taskId) || {}), task_id: s.taskId, title: s.label }));
      task.sourceLabels = _seqItems.map(s => s.label);
      task.sourceOrder  = sourceOrder;
    }
    closeSequenceModal();
    renderPlannerTasks(getFilteredPlannerTasks());
  } catch (e) {
    statusEl.textContent = 'Error: ' + e.message;
  }
}

// ── PDF Upload Modal ──────────────────────────────────────────────────────────

async function openPdfModal() {
  document.getElementById("pdf-modal-backdrop").style.display = "flex";
  document.getElementById("pdf-upload-status").textContent = "";
  document.getElementById("pdf-heading-results").style.display = "none";
  document.getElementById("pdf-upload-btn").style.display = "";
  document.getElementById("pdf-cancel-btn").style.display = "";
  document.getElementById("pdf-done-btn").style.display   = "none";
  closeUnitManage();
  await _loadUnitsIntoSelect();
  // Lock the unit selector to the active tracker unit's planner key
  const activeKey = getActiveUnit()?.planner_key;
  if (activeKey) {
    const sel = document.getElementById("pdf-unit-sel");
    if ([...sel.options].some(o => o.value === activeKey)) sel.value = activeKey;
  }
  updatePdfFilenamePreview();
  ["pdf-week","pdf-major","pdf-minor"].forEach(id =>
    document.getElementById(id).addEventListener("input", updatePdfFilenamePreview)
  );
  document.getElementById("pdf-unit-sel").addEventListener("change", updatePdfFilenamePreview);
}

// ── Unit management ───────────────────────────────────────────────────────────

let _unitManageMode = null; // 'add' | 'edit'

async function _loadUnitsIntoSelect() {
  try {
    const units = await api("/api/planner/units");
    const sel   = document.getElementById("pdf-unit-sel");
    const prev  = sel.value;
    sel.innerHTML = units.map(u =>
      `<option value="${esc(u.key)}">${esc(u.label || u.key)}</option>`
    ).join("");
    if (prev && [...sel.options].some(o => o.value === prev)) sel.value = prev;
  } catch (_) {}
}

function openAddUnit() {
  _unitManageMode = "add";
  const form = document.getElementById("unit-manage-form");
  document.getElementById("unit-key-input").style.display  = "";
  document.getElementById("unit-key-input").value          = "";
  document.getElementById("unit-label-input").value        = "";
  document.getElementById("unit-manage-status").textContent = "";
  form.style.display = "flex";
  document.getElementById("unit-key-input").focus();
}

function openEditUnit() {
  const sel = document.getElementById("pdf-unit-sel");
  if (!sel.value) return;
  _unitManageMode = "edit";
  document.getElementById("unit-key-input").style.display   = "none";
  document.getElementById("unit-label-input").value         = sel.options[sel.selectedIndex]?.text || "";
  document.getElementById("unit-manage-status").textContent = "";
  document.getElementById("unit-manage-form").style.display = "flex";
  document.getElementById("unit-label-input").focus();
}

function closeUnitManage() {
  document.getElementById("unit-manage-form").style.display  = "none";
  document.getElementById("unit-manage-status").textContent  = "";
  _unitManageMode = null;
}

async function saveUnitManage() {
  const statusEl = document.getElementById("unit-manage-status");
  if (_unitManageMode === "add") {
    const key   = document.getElementById("unit-key-input").value.trim().toUpperCase();
    const label = document.getElementById("unit-label-input").value.trim() || key;
    if (!key) { statusEl.textContent = "Enter a unit code."; return; }
    try {
      await api("/api/planner/units", { method: "POST", body: { key, label } });
      await _loadUnitsIntoSelect();
      document.getElementById("pdf-unit-sel").value = key;
      closeUnitManage();
      updatePdfFilenamePreview();
    } catch (e) { statusEl.textContent = "Error: " + e.message; }
  } else if (_unitManageMode === "edit") {
    const key   = document.getElementById("pdf-unit-sel").value;
    const label = document.getElementById("unit-label-input").value.trim();
    if (!label) { statusEl.textContent = "Enter a display name."; return; }
    try {
      await api(`/api/planner/units/${encodeURIComponent(key)}`, { method: "PATCH", body: { label } });
      await _loadUnitsIntoSelect();
      document.getElementById("pdf-unit-sel").value = key;
      closeUnitManage();
    } catch (e) { statusEl.textContent = "Error: " + e.message; }
  }
}

async function deleteSelectedUnit() {
  const sel   = document.getElementById("pdf-unit-sel");
  const label = sel.options[sel.selectedIndex]?.text || sel.value;
  if (!sel.value || !confirm(`Remove unit "${label}"?\n\nThe lecture PDFs won't be deleted.`)) return;
  try {
    await fetch(`/api/planner/units/${encodeURIComponent(sel.value)}`, { method: "DELETE" });
    await _loadUnitsIntoSelect();
    closeUnitManage();
  } catch (e) { alert("Error: " + e.message); }
}

function closePdfModal(e) {
  if (e && e.target !== document.getElementById("pdf-modal-backdrop")) return;
  document.getElementById("pdf-modal-backdrop").style.display = "none";
  document.getElementById("pdf-file-input").value = "";
  document.getElementById("pdf-file-name").textContent = "Choose PDF file…";
  document.getElementById("pdf-upload-status").textContent = "";
  document.getElementById("pdf-heading-results").style.display = "none";
  document.getElementById("pdf-mt-save-section").style.display = "none";
  document.getElementById("pdf-upload-btn").style.display = "";
  document.getElementById("pdf-cancel-btn").style.display = "";
  document.getElementById("pdf-done-btn").style.display   = "none";
}

function selectAllPdfHeadings(checked) {
  document.querySelectorAll(".pdf-mt-heading-cb").forEach(cb => { cb.checked = checked; });
}

async function savePdfMinorTopics() {
  const statusEl  = document.getElementById("pdf-mt-save-status");
  const outcomeId = parseInt(document.getElementById("pdf-mt-outcome-sel").value);
  if (!outcomeId) { statusEl.textContent = "Select a learning outcome first."; return; }

  const selected = [...document.querySelectorAll(".pdf-mt-heading-cb:checked")]
    .map(cb => cb.dataset.heading).filter(Boolean);
  if (!selected.length) { statusEl.textContent = "No headings selected."; return; }

  const filename = document.getElementById("pdf-file-name").textContent;
  const sourcePdf = (filename && filename !== "Choose PDF file…") ? filename : null;

  statusEl.textContent = "Saving…";
  try {
    await api("/api/minor-topics", {
      method: "POST",
      body: { outcome_id: outcomeId, names: selected, source_pdf: sourcePdf },
    });
    statusEl.style.color = "var(--green)";
    statusEl.textContent = `✓ Saved ${selected.length} minor topic(s) to tracker.`;
    document.getElementById("pdf-mt-save-section").style.display = "none";
  } catch (e) {
    statusEl.style.color = "var(--red)";
    statusEl.textContent = "Error: " + e.message;
  }
}

function onPdfFileChange() {
  const file = document.getElementById("pdf-file-input").files[0];
  document.getElementById("pdf-file-name").textContent = file ? file.name : "Choose PDF file…";
}

function updatePdfFilenamePreview() {
  const unit  = document.getElementById("pdf-unit-sel").value;
  const week  = document.getElementById("pdf-week").value;
  const major = document.getElementById("pdf-major").value.toLowerCase().replace(/[^a-z0-9]/g,"");
  const minor = document.getElementById("pdf-minor").value.toLowerCase().replace(/[^a-z0-9]/g,"");
  const el    = document.getElementById("pdf-filename-preview");
  if (unit && week && major && minor) {
    el.textContent = `Will save as: ${unit}_week${week}_${major}_${minor}.pdf`;
  } else {
    el.textContent = "Fill in all fields to see filename preview.";
  }
  el.style.color = "var(--text-muted)";
}

let _plannerNotePath = null;

function plannerPickNote() {
  openObsidianPicker((path) => {
    _plannerNotePath = path;
    const file = document.getElementById("pdf-file-input");
    if (file) file.value = "";
    onPdfFileChange?.();
    document.getElementById("pdf-note-name").textContent =
      "◆ " + path.split("/").pop() + " (no tokens used)";
  });
}

async function uploadPdf() {
  const unit  = document.getElementById("pdf-unit-sel").value;
  const week  = document.getElementById("pdf-week").value;
  const major = document.getElementById("pdf-major").value.trim();
  const minor = document.getElementById("pdf-minor").value.trim();
  const file  = document.getElementById("pdf-file-input").files[0];
  const statusEl = document.getElementById("pdf-upload-status");

  if (!week || !major || !minor) { statusEl.textContent = "Please fill in week, major topic, and minor topic."; return; }
  if (!file && !_plannerNotePath) { statusEl.textContent = "Choose a PDF file or pick an Obsidian note."; return; }

  statusEl.textContent = "Uploading and regenerating plan…";
  statusEl.style.color = "var(--text-muted)";

  const studyDays = document.getElementById("pdf-study-days").value;
  const startWhen = document.getElementById("pdf-start-when").value || "tomorrow";

  // Obsidian-note path: heading extraction is local — no upload, no AI
  if (_plannerNotePath && !file) {
    try {
      const res = await fetch("/api/obsidian/planner-task", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: _plannerNotePath, unit, week: parseInt(week),
          major, minor, start_when: startWhen,
          estimated_days: studyDays ? parseInt(studyDays) : null,
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      statusEl.textContent = `✓ Added from ${data.filename}`;
      statusEl.style.color = "var(--green)";
      _plannerNotePath = null;
      document.getElementById("pdf-note-name").textContent = "";
      await showPdfResults(data);
      return;
    } catch (e) {
      statusEl.textContent = "Error: " + e.message;
      statusEl.style.color = "var(--red)";
      return;
    }
  }

  const form = new FormData();
  form.append("file", file);
  form.append("unit", unit);
  form.append("week", week);
  form.append("major", major);
  form.append("minor", minor);
  form.append("start_when", startWhen);
  if (studyDays) form.append("estimated_days", studyDays);

  try {
    const res = await fetch("/api/planner/upload-pdf", { method: "POST", body: form });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();

    statusEl.textContent = `✓ Saved as ${data.filename}`;
    statusEl.style.color = "var(--green)";
    await showPdfResults(data);
  } catch (e) {
    statusEl.textContent = "Error: " + e.message;
    statusEl.style.color = "var(--red)";
  }
}

// Shared by the PDF-upload and Obsidian-note paths
async function showPdfResults(data) {
    const matched   = data.matchedTopics     || [];
    const unmatched = data.unmatchedHeadings || [];
    const total     = matched.length + unmatched.length;

    document.getElementById("pdf-results-summary").innerHTML =
      `<strong>${matched.length} of ${total} heading${total !== 1 ? "s" : ""} matched</strong> to minor topics in your tracker.` +
      (unmatched.length ? ` ${unmatched.length} not yet tracked.` : " Full coverage.");

    document.getElementById("pdf-matched-list").innerHTML = matched.length
      ? matched.map(m =>
          `<div class="pdf-result-item pdf-result-match">
            <span class="pdf-result-heading">${esc(m.heading)}</span>
            <span class="pdf-result-topic">→ ${esc(m.topicName)}</span>
          </div>`).join("")
      : '<span class="text-muted" style="font-size:12px">None</span>';

    document.getElementById("pdf-unmatched-list").innerHTML = unmatched.length
      ? unmatched.map(h =>
          `<div class="pdf-result-item pdf-result-none">${esc(h)}</div>`).join("")
      : '<span class="text-muted" style="font-size:12px">All headings already tracked</span>';

    // Populate save-to-tracker panel with the unmatched headings
    const saveSection = document.getElementById("pdf-mt-save-section");
    if (unmatched.length) {
      document.getElementById("pdf-mt-heading-list").innerHTML = unmatched.map(h =>
        `<label class="heading-check-row">
          <input type="checkbox" class="pdf-mt-heading-cb" data-heading="${esc(h)}" checked />
          <span>${esc(h)}</span>
        </label>`
      ).join("");
      document.getElementById("pdf-mt-save-status").textContent = "";
      await _populateOutcomeSelEl(document.getElementById("pdf-mt-outcome-sel"));
      saveSection.style.display = "";
    } else {
      saveSection.style.display = "none";
    }

    document.getElementById("pdf-heading-results").style.display = "block";
    document.getElementById("pdf-upload-btn").style.display  = "none";
    document.getElementById("pdf-cancel-btn").style.display  = "none";
    document.getElementById("pdf-done-btn").style.display    = "";

    loadPlanner();
}
