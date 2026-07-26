// ── Session Focus (3-topic picker + focused brief) ────────────────────────────

async function autoSelectFocusFromData(data) {
  // Session focus targets answered (tested) micro-topics — never untested ones —
  // ranked by review priority: weak(<10 Q) → weak(>=10 Q) → building → strong →
  // mastered. Both <70% weak buckets lead (barely-tested first to surface new weak
  // ground), then unproven "building", then strong, then mastered. Pulled straight from
  // the unified weakest-topics data so weak micro-topics hidden inside otherwise-OK
  // outcomes still surface — which the outcome-based planner sections missed.
  let candidates = [];
  try {
    const params = new URLSearchParams({ priority_order: "session-focus" });
    if (_activeUnitId) params.set("unit_id", _activeUnitId);
    const rows = await api(`/api/performance/weakest-topics?${params.toString()}`);
    candidates = rows
      .filter(r => !r.no_content)
      .map(r => ({
        id:           r.id,
        name:         r.name,
        subject_name: r.subject_name,
        topic_name:   r.topic_name,
        bloom_level:  r.bloom_level,
        accuracy:     r.accuracy,
      }));
  } catch (_) { /* fall back to no fill */ }

  // Only fill remaining slots — Today page review items take priority.
  const needed = 3 - _selectedFocusTopics.length;
  if (needed > 0) {
    const existingIds = new Set(_selectedFocusTopics.map(t => t.id));
    const fill = candidates.filter(c => !existingIds.has(c.id)).slice(0, needed);
    _selectedFocusTopics = [..._selectedFocusTopics, ...fill];
  }
  renderFocusSlots();
}

function renderFocusSlots() {
  const container = document.getElementById("focus-slots");
  if (!container) return;

  const slots = [];
  for (let i = 0; i < 3; i++) {
    const t = _selectedFocusTopics[i];
    if (t) {
      const accTxt   = t.accuracy != null ? `${t.accuracy}%` : "untested";
      const pillColor = t.accuracy != null ? pctColor(t.accuracy) : "";
      slots.push(`
        <div class="focus-slot">
          <div class="focus-slot-num"># ${i + 1}</div>
          <div class="focus-slot-name">${esc(t.name)}</div>
          <div class="focus-slot-meta">${esc(t.outcome_name)} · ${esc(t.subject_name)}</div>
          <div class="fp-mt-pills" style="margin-top:6px">
            <span class="fp-mt-pill" style="${pillColor ? `background:${pillColor};color:#fff;border-color:transparent` : ''}">Quiz ${accTxt}</span>
          </div>
          <button class="focus-slot-remove" onclick="removeFocusTopic(${t.id})" title="Remove">×</button>
        </div>`);
    } else {
      slots.push(`
        <div class="focus-slot focus-slot--empty" onclick="openFocusPicker()">
          + Add topic
        </div>`);
    }
  }
  container.innerHTML = slots.join("");
  _saveFocusSelection();
  renderTopicPromptCards();
}

function removeFocusTopic(id) {
  _selectedFocusTopics = _selectedFocusTopics.filter(t => t.id !== id);
  renderFocusSlots();
  if (_focusPickerOpen) renderFocusPicker();  // async but fire-and-forget is fine here
}

async function regenerateFocusTopics() {
  _selectedFocusTopics = [];
  // Pull the weakest tested topics directly (never untested).
  await autoSelectFocusFromData(_focusPlannerData);
}

function renderTopicPromptCards() {
  const container = document.getElementById("fp-subject-prompts");
  if (!container) return;
  _topicPrompts = {};

  if (!_selectedFocusTopics.length) {
    container.innerHTML = "";
    return;
  }

  container.innerHTML = _selectedFocusTopics.map((t, i) => `
    <div class="card fp-subject-card nblm-card" id="nblm-topic-${i}">
      <div class="card-header nblm-toggle" onclick="toggleNblmCard('nblm-topic-${i}')">
        <div>
          <div class="nblm-card-label">Focus Prompt ${i + 1}</div>
          <div class="card-title">${esc(t.name)}</div>
          <div class="text-muted" style="font-size:12px;margin-top:3px">${esc(t.outcome_name)} · ${esc(t.subject_name)}</div>
        </div>
        <span class="nblm-chevron">▶</span>
      </div>
      <div class="nblm-body">
        <div class="brief-prompt-wrap">
          <pre class="brief-prompt-text" id="fp-topic-prompt-${i}">Generating…</pre>
          <div class="brief-prompt-actions">
            <button class="btn btn-primary" onclick="copyTopicPrompt(${i})" id="fp-topic-copy-${i}">Copy</button>
          </div>
        </div>
      </div>
    </div>`).join("");

  _selectedFocusTopics.forEach(async (t, i) => {
    try {
      const result = await api("/api/session/topic-prompt", {
        method: "POST",
        body: { minor_topic_id: t.id },
      });
      _topicPrompts[i] = result.prompt;
      const el = document.getElementById(`fp-topic-prompt-${i}`);
      if (el) el.textContent = result.prompt;
    } catch (e) {
      const el = document.getElementById(`fp-topic-prompt-${i}`);
      if (el) el.textContent = `Error: ${e.message}`;
    }
  });
}

async function copyTopicPrompt(i) {
  const text = _topicPrompts[i];
  if (!text) return;
  await navigator.clipboard.writeText(text);
  const btn = document.getElementById(`fp-topic-copy-${i}`);
  if (btn) {
    btn.textContent = "Copied!";
    setTimeout(() => { btn.textContent = "Copy"; }, 1800);
  }
}

async function openFocusPicker() {
  _focusPickerOpen = true;
  const picker = document.getElementById("focus-picker");
  if (picker) picker.style.display = "block";
  await renderFocusPicker();
}

async function toggleFocusPicker() {
  _focusPickerOpen = !_focusPickerOpen;
  const picker = document.getElementById("focus-picker");
  if (!picker) return;
  picker.style.display = _focusPickerOpen ? "block" : "none";
  if (_focusPickerOpen) await renderFocusPicker();
}

async function renderFocusPicker() {
  const pickerList = document.getElementById("focus-picker-list");
  if (!pickerList) return;

  pickerList.innerHTML = '<div class="text-muted" style="padding:8px">Loading topics…</div>';

  // Load ALL minor topics for this unit (not just those from weak outcomes)
  let allMts = [];
  try {
    const unitParam = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
    allMts = await api(`/api/minor-topics/all${unitParam}`);
  } catch (e) {
    pickerList.innerHTML = `<div class="text-muted" style="padding:8px">Error loading topics: ${esc(e.message)}</div>`;
    return;
  }

  _allPickerTopics = {};
  for (const mt of allMts) {
    _allPickerTopics[mt.id] = {
      id:           mt.id,
      name:         mt.name,
      outcome_name: mt.outcome_name,
      subject_name: mt.subject_name,
      topic_name:   mt.topic_name,
      bloom_level:  mt.bloom_level,
      accuracy:     mt.accuracy,
      avg_conf:     mt.avg_conf,
      no_content:   !!mt.no_content,
    };
  }

  if (!allMts.length) {
    pickerList.innerHTML = '<div class="text-muted" style="padding:8px">No minor topics found — add some in Setup first.</div>';
    return;
  }

  // Group by subject
  const bySubject = {};
  for (const mt of allMts) {
    (bySubject[mt.subject_name] = bySubject[mt.subject_name] || []).push(mt);
  }

  const selectedIds = new Set(_selectedFocusTopics.map(t => t.id));

  pickerList.innerHTML = Object.entries(bySubject).map(([subj, mts]) => `
    <div class="focus-picker-group">
      <div class="focus-picker-group-label">${esc(subj)}</div>
      ${mts.map(mt => {
        const checked  = selectedIds.has(mt.id);
        const disabled = !checked && _selectedFocusTopics.length >= 3;
        const accTxt   = mt.accuracy != null ? `${mt.accuracy}%` : "untested";
        const confTxt  = mt.avg_conf != null ? `${mt.avg_conf}/5` : "unrated";
        const noContent = !!mt.no_content;
        const dueBadge = mt.due ? `<span class="wt-tier wt-tier--due">Due</span>` : "";
        return `
          <label class="focus-picker-item${disabled || noContent ? " focus-picker-item--disabled" : ""}${noContent ? " focus-picker-item--no-content" : ""}">
            <input type="checkbox"
              ${checked  ? "checked"  : ""}
              ${disabled || noContent ? "disabled" : ""}
              onchange="toggleFocusTopic(${mt.id}, this.checked)" />
            <span class="focus-picker-item-name">${esc(mt.name)}</span>
            ${dueBadge}
            ${noContent ? `<span class="focus-picker-no-content-badge" title="No quiz content found — click to clear tag" onclick="event.preventDefault();clearNoContent(${mt.id})">No Content ×</span>` : ""}
            <span class="focus-picker-item-meta">${esc(mt.outcome_name)} · Quiz ${accTxt} · Conf ${confTxt}</span>
          </label>`;
      }).join("")}
    </div>
  `).join("");
}

function toggleFocusTopic(id, checked) {
  const mt = _allPickerTopics[id];
  if (!mt) return;
  if (checked) {
    if (_selectedFocusTopics.length >= 3) return;
    _selectedFocusTopics.push(mt);
  } else {
    _selectedFocusTopics = _selectedFocusTopics.filter(t => t.id !== id);
  }
  renderFocusSlots();
  renderFocusPicker();  // async — fire and forget, updates checkboxes
}

async function clearNoContent(id) {
  try {
    await api(`/api/minor-topics/${id}/no-content`, { method: "POST", body: { no_content: false } });
    if (_allPickerTopics[id]) _allPickerTopics[id].no_content = false;
    await renderFocusPicker();
  } catch (e) {
    alert(`Could not clear tag: ${e.message}`);
  }
}

async function generateFocusedBrief() {
  const statusEl = document.getElementById("focus-brief-status");
  if (!_selectedFocusTopics.length) {
    statusEl.textContent = "Select at least one topic first.";
    return;
  }

  statusEl.textContent = "Generating…";
  const card = document.getElementById("focus-brief-card");
  if (card) card.style.display = "none";

  try {
    const result = await api("/api/session/brief", {
      method: "POST",
      body:   { minor_topic_ids: _selectedFocusTopics.map(t => t.id) },
    });
    _focusBriefText = result.prompt;
    document.getElementById("focus-brief-text").textContent = result.prompt;
    if (card) card.style.display = "block";
    statusEl.textContent = "";
  } catch (e) {
    statusEl.textContent = `Error: ${e.message}`;
  }
}

async function copyFocusedBrief() {
  if (!_focusBriefText) return;
  await navigator.clipboard.writeText(_focusBriefText);
  const btn  = document.getElementById("focus-copy-btn");
  const orig = btn.textContent;
  btn.textContent = "Copied!";
  setTimeout(() => { btn.textContent = orig; }, 1800);
}

// ── Focus Quiz (generate quiz from session focus topics) ──────────────────────

// One-click quiz generation from session focus topics.
// The backend auto-resolves which notebook source PDFs cover the focus topics —
// the user never needs to pick a notebook.
async function openFocusQuizPicker() {
  // Kept for backward compatibility with any old onclick — just delegates.
  await generateFocusQuiz();
}

function closeFocusQuizPicker() {
  const backdrop = document.getElementById("focus-quiz-modal-backdrop");
  if (backdrop) backdrop.style.display = "none";
}

async function generateFocusQuiz() {
  if (!_selectedFocusTopics.length) {
    alert("Select at least one focus topic first.");
    return;
  }
  if (!_activeUnitId) {
    alert("No unit selected.");
    return;
  }

  const status = document.getElementById("focus-brief-status");
  const btn    = document.getElementById("session-quiz-btn");
  if (status) status.textContent = "Generating quiz… (analysing bloom gaps, finding source PDFs)";
  if (btn) btn.disabled = true;

  try {
    const result = await api("/api/session/focus-quiz", {
      method: "POST",
      body: {
        unit_id:         _activeUnitId,
        minor_topic_ids: _selectedFocusTopics.map(t => t.id),
        n_questions:     20,
        question_format: "mcq",
      },
    });

    if (!result.questions || !result.questions.length) {
      if (status) status.textContent = "No questions generated. Try again.";
      return;
    }
    if (status) status.textContent = "";
    _launchQuizFromResult(result, _selectedFocusTopics.map(t => t.id));
  } catch (e) {
    if (status) status.textContent = "Error: " + e.message;
  } finally {
    if (btn) btn.disabled = false;
  }
}

// Open the quiz view for a generated focus/review quiz result.
// Shared by generateFocusQuiz (session focus) and generateReviewQuiz (spaced rep).
function _launchQuizFromResult(result, fallbackTopicIds) {
  // Store focus-quiz context so submitQuiz can auto-check Today topics
  _focusQuizTopicIds = result.minor_topic_ids || fallbackTopicIds;
  _focusQuizUnitId   = result.unit_id || _activeUnitId;

  navigateTo("notebooks");              // loadNotebooks resets _currentNotebookId
  _currentNotebookId = result.notebook_id;  // restore after navigate
  _quizInProgress    = true;
  _nbShowView("quiz");
  _quizQuestions = result.questions;
  _quizAnswers   = [];
  _quizIndex     = 0;
  _quizSaved     = false;
  _quizSaving    = false;
  renderQuizQuestion(_quizIndex);
}
