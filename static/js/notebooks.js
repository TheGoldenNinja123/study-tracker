// ── Notebooks ─────────────────────────────────────────────────────────────────

let _currentNotebookId = null;
let _currentNotebook   = null;
let _quizQuestions     = [];
let _quizIndex         = 0;
let _quizAnswers       = [];
let _quizInProgress      = false;  // persists across navigation; cleared only on submit/end/close
let _quizSaved           = false;  // true once this quiz's results are saved to performance
let _quizSaving          = false;  // in-flight guard against double-save
let _quizEndConfirming   = false;  // true while the inline "Yes / Cancel" end-prompt is showing
let _quizMode            = "notebook"; // "notebook" | "mistakes" — controls submit target + back navigation
let _quizViewId          = "nb-quiz-view"; // DOM container the shared quiz renderer writes into
// Set when quiz originates from the session focus (focus-quiz endpoint)
let _focusQuizTopicIds = null;  // Array<int> | null
let _focusQuizUnitId   = null;  // int | null

function _nbShowView(view) {
  // view: 'list' | 'detail' | 'quiz'
  document.getElementById("nb-list-view").style.display   = view === "list"   ? "" : "none";
  document.getElementById("nb-detail-view").style.display = view === "detail" ? "" : "none";
  document.getElementById("nb-quiz-view").style.display   = view === "quiz"   ? "" : "none";
}

async function loadNotebooks() {
  if (_quizInProgress && _quizMode === "notebook") {
    _nbShowView("quiz");
    renderQuizQuestion(_quizIndex);
    return;
  }
  _nbShowView("list");
  _currentNotebookId = null;
  _currentNotebook   = null;
  const params = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
  const [notebooks, allSessions] = await Promise.all([
    api(`/api/notebooks${params}`),
    api(`/api/dashboard/notebook-sessions${params}`).catch(() => []),
  ]);
  const el = document.getElementById("nb-list");
  if (!notebooks.length) {
    el.innerHTML = '<div class="empty" style="padding:32px 0">No notebooks yet. Create one to get started.</div>';
    return;
  }

  // Per-notebook quiz history: chronological accuracies for the sparkline,
  // plus overall accuracy and session count for the stat chip.
  const byNb = {};
  for (const s of allSessions) {
    if (s.notebook_id == null || s.accuracy == null) continue;
    (byNb[s.notebook_id] ??= []).push(s);
  }
  const nbStats = {};
  for (const [id, ss] of Object.entries(byNb)) {
    ss.sort((a, b) => (a.created_at || "").localeCompare(b.created_at || ""));
    const correct = ss.reduce((t, s) => t + s.correct, 0);
    const total   = ss.reduce((t, s) => t + s.total, 0);
    nbStats[id] = {
      spark: ss.slice(-12).map(s => s.accuracy),
      avg:   total ? Math.round((correct / total) * 1000) / 10 : null,
      count: ss.length,
      last:  (ss[ss.length - 1].created_at || "").slice(0, 10),
    };
  }
  const chipClass = a => a >= 85 ? "nb-acc--high" : a >= 70 ? "nb-acc--mid" : "nb-acc--low";

  el.innerHTML = notebooks.map(n => {
    const st = nbStats[n.id];
    const statsHtml = st ? `
      <div class="nb-card-stats">
        ${sparklineSVG(st.spark)}
        <span class="nb-acc ${chipClass(st.avg)}">${st.avg}%</span>
        <span class="nb-card-meta">${st.count} quiz${st.count !== 1 ? "zes" : ""} · last ${st.last}</span>
      </div>` : `
      <div class="nb-card-stats">
        <span class="nb-card-meta">not quizzed yet</span>
      </div>`;
    return `
    <div class="nb-card">
      <div class="nb-card-info">
        <div class="nb-card-name">${esc(n.name)}</div>
        <div class="nb-card-meta">${n.source_count} PDF${n.source_count !== 1 ? "s" : ""} · Created ${n.created_at.slice(0, 10)}</div>
        ${n.description ? `<div class="nb-card-meta" style="margin-top:2px">${esc(n.description)}</div>` : ""}
      </div>
      ${statsHtml}
      <div class="nb-card-actions">
        <button class="btn btn-primary nb-open-btn" data-id="${n.id}">Open</button>
        <button class="btn btn-ghost nb-del-btn" data-id="${n.id}" data-name="${esc(n.name)}">✕</button>
      </div>
    </div>`;
  }).join("");
  el.querySelectorAll(".nb-open-btn").forEach(btn =>
    btn.addEventListener("click", () => openNotebook(parseInt(btn.dataset.id))));
  el.querySelectorAll(".nb-del-btn").forEach(btn =>
    btn.addEventListener("click", () => deleteNotebook(parseInt(btn.dataset.id), btn.dataset.name, btn)));
}

async function openNotebook(id) {
  const notebooks = await api("/api/notebooks");
  _currentNotebook = notebooks.find(n => n.id === id) || { id, name: "Notebook", description: "" };
  _currentNotebookId = id;
  document.getElementById("nb-detail-title").textContent = _currentNotebook.name;
  _nbShowView("detail");
  await _renderSources();
}

function closeNotebook() {
  _quizInProgress = false;
  _nbShowView("list");
  loadNotebooks();
}

let _nbTopicOptions = [];

async function _renderSources() {
  const [sources, topicOpts] = await Promise.all([
    api(`/api/notebooks/${_currentNotebookId}/sources`),
    api(`/api/notebooks/${_currentNotebookId}/topic-options`),
  ]);
  _nbTopicOptions = topicOpts || [];
  const el = document.getElementById("nb-sources-list");
  if (!sources.length) {
    el.innerHTML = '<div class="empty" style="padding:16px 0;color:var(--text-muted)">No PDFs added yet. Click "+ Add PDF" to link lecture PDFs.</div>';
    return;
  }
  el.innerHTML = sources.map(s => {
    const tagged = s.topics || [];
    const taggedIds = new Set(tagged.map(t => t.id));
    const chips = tagged.map(t =>
      `<span class="nb-topic-chip">${esc(t.name)}<button onclick="removeSourceTopic(${s.id}, ${t.id})" title="Remove">✕</button></span>`
    ).join("");
    const opts = _nbTopicOptions
      .filter(t => !taggedIds.has(t.id))
      .map(t => `<option value="${t.id}">${esc(t.subject_name ? t.subject_name + " › " : "")}${esc(t.name)}</option>`)
      .join("");
    return `
    <div class="nb-source-item">
      <div class="nb-source-info">
        <div class="nb-source-title">${esc(s.title || s.filename || "Untitled")}</div>
        <div class="nb-source-meta">${esc(s.unit || "")}${s.filename ? " · " + esc(s.filename) : ""}</div>
        <div class="nb-source-topics">
          ${chips || '<span class="nb-topic-none">No topic tagged</span>'}
          <select class="nb-topic-add" onchange="addSourceTopic(${s.id}, this.value); this.value='';">
            <option value="">+ Tag topic…</option>
            ${opts}
          </select>
        </div>
      </div>
      <span class="nb-text-badge ${s.has_text ? "ready" : "pending"}">${s.has_text ? "Text ready" : "No text"}</span>
      <button class="btn btn-ghost" style="padding:4px 8px" onclick="removeSource(${s.id})">✕</button>
    </div>`;
  }).join("");
}

async function addSourceTopic(sourceId, topicId) {
  topicId = parseInt(topicId);
  if (!topicId) return;
  // Re-fetch current tags for this source, add, and save (keeps it simple/correct).
  const sources = await api(`/api/notebooks/${_currentNotebookId}/sources`);
  const src = sources.find(s => s.id === sourceId);
  const ids = new Set((src?.topics || []).map(t => t.id));
  ids.add(topicId);
  await api(`/api/notebooks/sources/${sourceId}/topics`, { method: "PUT", body: { topic_ids: [...ids] } });
  await _renderSources();
}

async function removeSourceTopic(sourceId, topicId) {
  const sources = await api(`/api/notebooks/${_currentNotebookId}/sources`);
  const src = sources.find(s => s.id === sourceId);
  const ids = (src?.topics || []).map(t => t.id).filter(id => id !== topicId);
  await api(`/api/notebooks/sources/${sourceId}/topics`, { method: "PUT", body: { topic_ids: ids } });
  await _renderSources();
}

function deleteNotebook(id, name, btn) {
  armDelete(btn, async () => {
    await api(`/api/notebooks/${id}`, { method: "DELETE" });
    loadNotebooks();
  });
}

async function removeSource(sourceId) {
  await api(`/api/notebooks/sources/${sourceId}`, { method: "DELETE" });
  await _renderSources();
}

// ── Create Notebook modal ──────────────────────────────────────

function openCreateNotebook() {
  document.getElementById("nb-create-name").value  = "";
  document.getElementById("nb-create-desc").value  = "";
  document.getElementById("nb-create-status").textContent = "";
  document.getElementById("nb-create-backdrop").style.display = "";
  setTimeout(() => document.getElementById("nb-create-name").focus(), 50);
}

function closeCreateNotebook() {
  document.getElementById("nb-create-backdrop").style.display = "none";
}

async function saveCreateNotebook() {
  const name = document.getElementById("nb-create-name").value.trim();
  const desc = document.getElementById("nb-create-desc").value.trim();
  const status = document.getElementById("nb-create-status");
  if (!name) { status.textContent = "Name is required."; return; }
  status.textContent = "Saving…";
  try {
    const nb = await api("/api/notebooks", { method: "POST", body: { name, description: desc || null, unit_id: _activeUnitId || null } });
    closeCreateNotebook();
    openNotebook(nb.id);
  } catch (e) {
    status.textContent = "Error: " + e.message;
  }
}

// ── Add Source modal ───────────────────────────────────────────

async function openAddSource() {
  const status = document.getElementById("nb-source-status");
  status.textContent = "Loading available PDFs…";
  document.getElementById("nb-source-backdrop").style.display = "";
  document.getElementById("nb-source-list").innerHTML = "";
  // Reset to planner tab, clear upload state
  switchAddSourceTab("planner");
  document.getElementById("nb-upload-file").value = "";
  document.getElementById("nb-upload-title").value = "";
  document.getElementById("nb-upload-file-name").textContent = "No file chosen";
  document.getElementById("nb-upload-status").textContent = "";

  try {
    const today = await api("/api/planner/today");
    const tasks = (today.tasks || []).filter(t => t.type === "lecture" || t.type === "group");

    let items = [];
    for (const t of tasks) {
      if (t.type === "lecture" && t.filePath) {
        const fname = t.filePath.split("/").pop();
        items.push({
          task_id:  t.id,
          filename: fname,
          unit:     t.unit || "",
          title:    (t.title || fname).replace(/^Study:\s*/i, ""),
          group:    null,
        });
      } else if (t.type === "group" && t.sources && t.sources.length) {
        for (const s of t.sources) {
          items.push({ ...s, group: t.title });
        }
      }
    }

    if (!items.length) {
      status.textContent = "No lecture PDFs found in today's planner. Upload PDFs via the Study Planner first.";
      return;
    }

    status.textContent = "";
    document.getElementById("nb-source-list").innerHTML = items.map((item, i) => `
      <label style="display:flex;align-items:center;gap:10px;padding:8px 4px;cursor:pointer;font-size:13px">
        <input type="checkbox" class="nb-src-check" data-idx="${i}" style="accent-color:var(--primary)">
        <span>
          <strong>${esc(item.title)}</strong>
          <span style="color:var(--text-muted)"> · ${esc(item.unit)}</span>
          ${item.group ? `<span style="color:var(--text-muted)"> · ${esc(item.group)}</span>` : ""}
          <br><span style="color:var(--text-muted);font-size:11px">${esc(item.filename)}</span>
        </span>
      </label>
    `).join("");

    // Store items on the modal for retrieval
    document.getElementById("nb-source-list").dataset.items = JSON.stringify(items);
  } catch (e) {
    status.textContent = "Error loading PDFs: " + e.message;
  }
}

function closeAddSource() {
  document.getElementById("nb-source-backdrop").style.display = "none";
}

function switchAddSourceTab(tab) {
  const isPlanner = tab === "planner";
  document.getElementById("nb-src-pane-planner").style.display = isPlanner ? "" : "none";
  document.getElementById("nb-src-pane-upload").style.display  = isPlanner ? "none" : "";
  document.getElementById("nb-src-tab-planner").style.borderBottomColor = isPlanner ? "var(--primary)" : "transparent";
  document.getElementById("nb-src-tab-upload").style.borderBottomColor  = isPlanner ? "transparent" : "var(--primary)";
}

async function uploadSourcePdf() {
  const fileInput = document.getElementById("nb-upload-file");
  const titleInput = document.getElementById("nb-upload-title");
  const status = document.getElementById("nb-upload-status");

  if (!fileInput.files.length) { status.textContent = "Please choose a PDF file."; return; }

  const formData = new FormData();
  formData.append("file", fileInput.files[0]);
  formData.append("title", titleInput.value.trim());

  status.textContent = "Uploading and extracting text… this may take a moment.";
  try {
    const resp = await fetch(`/api/notebooks/${_currentNotebookId}/upload-source`, {
      method: "POST",
      body: formData,
    });
    if (!resp.ok) throw new Error(await resp.text());
    status.textContent = "Done!";
    await _renderSources();
    setTimeout(() => closeAddSource(), 1000);
  } catch (e) {
    status.textContent = "Error: " + e.message;
  }
}

async function addSelectedSources() {
  const listEl  = document.getElementById("nb-source-list");
  const status  = document.getElementById("nb-source-status");
  const items   = JSON.parse(listEl.dataset.items || "[]");
  const checked = [...listEl.querySelectorAll(".nb-src-check:checked")];
  if (!checked.length) { status.textContent = "Select at least one PDF."; return; }

  status.textContent = `Adding ${checked.length} source(s)… (text extraction may take a moment)`;
  let added = 0;
  for (const cb of checked) {
    const item = items[parseInt(cb.dataset.idx)];
    try {
      await api(`/api/notebooks/${_currentNotebookId}/sources`, {
        method: "POST",
        body: item,
      });
      added++;
    } catch (e) {
      // continue on individual failure
    }
  }
  status.textContent = `Added ${added} source(s).`;
  await _renderSources();
  setTimeout(() => {
    closeAddSource();
  }, 1200);
}
