// ── Mistakes (wrong-question review) ──────────────────────────────────────────

function _mistakesShowView(view) {
  // view: 'overview' | 'quiz'
  const ov = document.getElementById("mistakes-overview");
  const qz = document.getElementById("mistakes-quiz-view");
  if (ov) ov.style.display = view === "overview" ? "" : "none";
  if (qz) qz.style.display = view === "quiz"     ? "" : "none";
}

async function loadMistakes() {
  // Resume an in-progress mistakes quiz if the student navigated away and back.
  if (_quizInProgress && _quizMode === "mistakes") {
    _mistakesShowView("quiz");
    renderQuizQuestion(_quizIndex);
    return;
  }
  _mistakesShowView("overview");

  const summaryEl = document.getElementById("mistakes-summary");
  const listEl    = document.getElementById("mistakes-list");
  const quizBtn   = document.getElementById("mistakes-quiz-all-btn");
  listEl.innerHTML = '<div class="empty"><strong>Loading…</strong></div>';

  const params = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
  let data;
  try {
    data = await api(`/api/mistakes${params}`);
  } catch (e) {
    listEl.innerHTML = `<div class="empty">Couldn't load mistakes: ${esc(e.message)}</div>`;
    return;
  }

  const waitingNote = data.waiting
    ? ` ${data.waiting} corrected mistake${data.waiting !== 1 ? "s are" : " is"} sitting out the 4-day confirmation gap.`
    : "";

  if (!data.total) {
    summaryEl.textContent = data.waiting
      ? `No mistakes ready to review.${waitingNote}`
      : "No outstanding mistakes 🎉";
    if (quizBtn) quizBtn.disabled = true;
    listEl.innerHTML = data.waiting
      ? `<div class="empty" style="padding:32px 0">Nothing quizzable right now — ${data.waiting} corrected mistake${data.waiting !== 1 ? "s" : ""} will return for a confirmation check after the 4-day gap.</div>`
      : '<div class="empty" style="padding:32px 0">Nothing to review — every mistake has been corrected and confirmed. Keep it up!</div>';
    return;
  }

  if (quizBtn) quizBtn.disabled = false;
  const confirmNote = data.confirm
    ? ` (${data.confirm} ${data.confirm !== 1 ? "are" : "is a"} confirmation check${data.confirm !== 1 ? "s" : ""} — get them right to clear them for good)`
    : "";
  summaryEl.textContent = `${data.total} question${data.total !== 1 ? "s" : ""} to review, across ${data.by_subject.length} subject${data.by_subject.length !== 1 ? "s" : ""}${confirmNote}. Most-missed first.${waitingNote}`;

  const maxCount = Math.max(...data.by_subject.map(s => s.count), 1);
  listEl.innerHTML = data.by_subject.map(s => {
    const topicRows = s.topics.map(t => `
      <div class="review-item" style="padding-left:28px">
        <div>
          <div class="outcome-name">${esc(t.topic_name)}</div>
          <div class="outcome-meta">${t.count} to review</div>
        </div>
        <span></span><span></span>
        <button class="btn btn-ghost" onclick="startMistakesQuiz(${s.subject_id}, ${t.topic_id})">Quiz topic</button>
      </div>`).join("");
    return `
      <div class="review-item" style="background:var(--surface-2);border-color:var(--primary)">
        <div>
          <div class="outcome-name" style="font-size:14px">${esc(s.subject_name)}</div>
          <div class="outcome-meta">${s.count} question${s.count !== 1 ? "s" : ""} to review</div>
          <div class="mistake-bar"><div class="mistake-bar-fill" style="width:${Math.round((s.count / maxCount) * 100)}%"></div></div>
        </div>
        <span></span><span></span>
        <button class="btn btn-primary" onclick="startMistakesQuiz(${s.subject_id}, null)">Quiz subject</button>
      </div>
      ${topicRows}`;
  }).join("");
}

async function startMistakesQuiz(subjectId, topicId) {
  const n = parseInt(document.getElementById("mistakes-count")?.value) || 20;
  let data;
  try {
    data = await api("/api/mistakes/quiz", {
      method: "POST",
      body: { unit_id: _activeUnitId || null, subject_id: subjectId, topic_id: topicId, n },
    });
  } catch (e) {
    alert("Couldn't build the quiz: " + e.message);
    return;
  }
  if (!data.questions || !data.questions.length) {
    alert("No mistakes to quiz on for that selection.");
    return;
  }

  _quizMode       = "mistakes";
  _quizViewId     = "mistakes-quiz-view";
  _quizQuestions  = data.questions;
  _quizIndex      = 0;
  _quizAnswers    = [];
  _quizSaved      = false;
  _quizSaving     = false;
  _quizInProgress = true;
  _quizEndConfirming = false;
  _mistakesShowView("quiz");
  renderQuizQuestion(0);
}

async function submitMistakesQuiz() {
  const statusEl = document.getElementById("quiz-submit-status");
  if (!statusEl) return;
  if (_quizSaved || _quizSaving) return;
  _quizSaving = true;

  const saveBtn = document.getElementById("quiz-save-btn");
  if (saveBtn) { saveBtn.disabled = true; saveBtn.textContent = "Saving…"; }
  statusEl.textContent = "Saving your results…";

  const now = new Date();
  const questions_with_answers = _quizQuestions.map((q, i) => ({
    text:           q.text,
    option_a:       q.option_a,
    option_b:       q.option_b,
    option_c:       q.option_c,
    option_d:       q.option_d,
    correct_answer: q.correct_answer,
    user_answer:    _quizAnswers[i] || "?",
    explanation:    q.explanation || "",
    bloom_level:    q.bloom_level || "recall",
    minor_topic:    q.minor_topic || null,
    minor_topic_id: q.minor_topic_id ?? null,
  }));

  try {
    const result = await api("/api/mistakes/submit", {
      method: "POST",
      body: {
        session_name: `Mistakes Review — ${now.toLocaleDateString()}`,
        questions_with_answers,
        unit_id: _activeUnitId || null,
      },
    });
    _quizSaved      = true;
    _quizInProgress = false;
    const fixed = questions_with_answers.filter(q => q.user_answer === q.correct_answer).length;
    statusEl.textContent = `Saved ✓  ${result.correct}/${result.total} correct — ${fixed} mistake${fixed !== 1 ? "s" : ""} corrected. Each clears for good after a second correct answer 4+ days from now.`;
    if (saveBtn) { saveBtn.disabled = true; saveBtn.textContent = "Saved ✓"; }
  } catch (e) {
    statusEl.textContent = "Couldn't save automatically: " + e.message + " — click Retry to save.";
    if (saveBtn) { saveBtn.disabled = false; saveBtn.textContent = "Retry save"; }
  } finally {
    _quizSaving = false;
  }
}

function closeMistakesQuiz() {
  _quizInProgress    = false;
  _quizEndConfirming = false;
  _quizQuestions     = [];
  _quizAnswers       = [];
  _quizIndex         = 0;
  _quizMode          = "notebook";   // restore defaults for the notebook quiz path
  _quizViewId        = "nb-quiz-view";
  _mistakesShowView("overview");
  loadMistakes();
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

// ── Chemistry / science notation renderer ────────────────────────────────────
// Converts plain-text chemical formulas and scientific notation to HTML with
// proper <sub> and <sup> tags. Safe: HTML-escapes first, then inserts only
// known-safe <sub>/<sup> tags.

function _processChemToken(token) {
  // Separate a trailing ionic charge (optional digits + +/-) from the formula core.
  // e.g. "Ca2+" → core "Ca",  charge "2+"
  //      "Na+"  → core "Na",  charge "+"
  //      "H2SO4"→ core "H2SO4", no charge
  const chargeMatch = token.match(/^(.*?)(\d*[+\-])$/);
  let core, chargeHtml;
  if (chargeMatch && chargeMatch[2]) {
    core      = chargeMatch[1];
    chargeHtml = `<sup>${chargeMatch[2]}</sup>`;
  } else {
    core      = token;
    chargeHtml = "";
  }
  // Subscript remaining digit runs in the core (atom counts)
  const coreHtml = core.replace(/(\d+)/g, "<sub>$1</sub>");
  return coreHtml + chargeHtml;
}

function renderChem(raw) {
  if (raw == null) return "";
  // Step 1 — HTML-escape (security first)
  let s = String(raw)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

  // Step 2 — Scientific notation: "6.02 × 10^23", "1.5 x 10^-4", "10^-19"
  // Using × (×) and − (−) to avoid encoding issues with literal Unicode in regex
  s = s.replace(/([\d.,]+)\s*[×xX]\s*10\^([−\-]?\d+)/g,
    (_, c, e) => `${c} &times; 10<sup>${e.replace(/−/g, "-")}</sup>`);
  s = s.replace(/\b10\^([−\-]?\d+)/g,
    (_, e) => `10<sup>${e.replace(/−/g, "-")}</sup>`);

  // Step 3 — Remaining explicit-caret superscripts: x^2, R^2, y^-1, ^14C
  s = s.replace(/\^([−\-]?\d*[+\-]?)/g, (_, e) => e ? `<sup>${e.replace(/−/g, "-")}</sup>` : "^");

  // Step 4 — Chemical formula tokens
  // Match a capital letter followed by any letters/digits, then optionally a trailing charge.
  // Use (?![A-Za-z\d]) instead of trailing \b so that tokens ending in + or - are captured
  // correctly (+ and - are non-word chars so \b fails after them).
  s = s.replace(/\b([A-Z][A-Za-z\d]*[+\-]?)(?![A-Za-z\d])/g, (match) => {
    const body    = match.replace(/[+\-]$/, "");
    const hasDigit  = /\d/.test(body);
    const hasCharge = /[+\-]$/.test(match);
    // hasSecondCap: a capital letter appears after position 0 (multi-element formula)
    const hasSecondCap = /[A-Z]/.test(body.slice(1));

    // Skip if no distinguishing chemistry feature
    if (!hasDigit && !hasCharge && !hasSecondCap) return match;
    // Skip all-uppercase abbreviations with no digits (DNA, ATP, RNA, IUPAC, etc.)
    if (/^[A-Z]+$/.test(body) && !hasDigit) return match;

    return _processChemToken(match);
  });

  return s;
}

// ── Past Papers ───────────────────────────────────────────────────────────────

async function loadPastPapers() {
  const ul = document.getElementById("past-papers-list");
  if (!ul) return;
  const unitParam = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
  const papers = await api(`/api/past-papers${unitParam}`);
  if (!papers.length) {
    ul.innerHTML = '<li class="text-muted" style="font-size:13px;padding:8px">No past papers uploaded yet.</li>';
    return;
  }
  ul.innerHTML = "";
  papers.forEach(p => {
    const li = document.createElement("li");
    li.id = `pp-li-${p.id}`;
    li.innerHTML = `
      <div><span class="item-name">${esc(p.title || p.filename)}</span>
      <span class="item-meta"> · ${esc(p.created_at?.slice(0,10) || "")}</span></div>
      <div class="item-actions">
        <button class="del-btn" title="Delete">✕</button>
      </div>`;
    li.querySelector(".del-btn").addEventListener("click", () => deletePastPaper(p.id, p.title || p.filename));
    ul.appendChild(li);
  });
}

async function uploadPastPaper() {
  const fileInput = document.getElementById("pp-file");
  const status = document.getElementById("pp-status");
  if (!fileInput.files.length) { status.textContent = "Choose a PDF first."; return; }
  const formData = new FormData();
  formData.append("file", fileInput.files[0]);
  formData.append("title", document.getElementById("pp-title").value.trim());
  if (_activeUnitId) formData.append("unit_id", _activeUnitId);
  status.textContent = "Uploading and extracting questions…";
  try {
    const resp = await fetch("/api/past-papers", { method: "POST", body: formData });
    if (!resp.ok) throw new Error(await resp.text());
    const data = await resp.json();
    status.textContent = `Done — extracted ${data.n_questions} questions.`;
    fileInput.value = "";
    document.getElementById("pp-filename").textContent = "No file chosen";
    document.getElementById("pp-title").value = "";
    await loadPastPapers();
  } catch (e) {
    status.textContent = "Error: " + e.message;
  }
}

async function deletePastPaper(id, name) {
  if (!confirm(`Delete past paper "${name}"?`)) return;
  await api(`/api/past-papers/${id}`, { method: "DELETE" });
  await loadPastPapers();
}

// ── Integration Quiz ──────────────────────────────────────────────────────────

async function openIntegrationQuizModal() {
  const el = document.getElementById("integration-nb-sources");
  const status = document.getElementById("integration-quiz-status");
  status.textContent = "";
  el.innerHTML = '<div class="text-muted" style="font-size:13px">Loading notebooks…</div>';
  document.getElementById("integration-nq").value = 10;
  document.getElementById("integration-nq-label").textContent = "10";
  document.getElementById("integration-quiz-modal-backdrop").style.display = "";

  try {
    const unitParam = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
    const notebooks = await api(`/api/notebooks${unitParam}`);
    if (!notebooks.length) {
      el.innerHTML = '<div class="text-muted" style="font-size:13px">No notebooks for this unit yet.</div>';
      return;
    }
    // Load sources for notebooks in the active unit only
    const allSources = await Promise.all(notebooks.map(async nb => {
      const sources = await api(`/api/notebooks/${nb.id}/sources`);
      return sources.map(s => ({ ...s, notebook_name: nb.name }));
    }));
    const flat = allSources.flat().filter(s => s.extracted_text || s.has_text);
    if (!flat.length) {
      el.innerHTML = '<div class="text-muted" style="font-size:13px">No sources with extracted text found. Add PDFs to your notebooks first.</div>';
      return;
    }
    // Group by notebook
    const byNb = {};
    flat.forEach(s => {
      if (!byNb[s.notebook_name]) byNb[s.notebook_name] = [];
      byNb[s.notebook_name].push(s);
    });
    el.innerHTML = Object.entries(byNb).map(([nbName, sources]) => `
      <div>
        <div style="font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:var(--text-muted);margin-bottom:4px">${esc(nbName)}</div>
        ${sources.map(s => `
          <label style="display:flex;align-items:center;gap:10px;padding:6px 4px;cursor:pointer;font-size:13px">
            <input type="checkbox" class="integration-src-check" data-id="${s.id}" style="accent-color:var(--primary)">
            <span>${esc(s.title || s.filename || "Untitled")}</span>
          </label>`).join("")}
      </div>`).join("");
  } catch (e) {
    el.innerHTML = `<div class="text-muted">Error: ${esc(e.message)}</div>`;
  }
}

function closeIntegrationQuizModal() {
  document.getElementById("integration-quiz-modal-backdrop").style.display = "none";
}

async function generateIntegrationQuiz() {
  const checked = [...document.querySelectorAll(".integration-src-check:checked")];
  const status = document.getElementById("integration-quiz-status");
  if (checked.length < 2) { status.textContent = "Select at least 2 sources from different topics."; return; }
  const sourceIds   = checked.map(cb => parseInt(cb.dataset.id));
  const nQuestions  = parseInt(document.getElementById("integration-nq").value);
  const qFormat     = document.querySelector("input[name='integration-quiz-format']:checked")?.value || "mcq";
  const btn = document.getElementById("integration-gen-btn");
  btn.disabled = true;
  status.textContent = "Generating integration quiz… this may take a moment.";
  try {
    const result = await api("/api/notebooks/integration-quiz", {
      method: "POST",
      body: { source_ids: sourceIds, n_questions: nQuestions, question_format: qFormat, unit_id: _activeUnitId || null },
    });
    closeIntegrationQuizModal();
    navigateTo("notebooks");
    _currentNotebookId = result.notebook_id || null;
    _focusQuizTopicIds = null;
    _focusQuizUnitId   = null;
    _quizQuestions  = result.questions || [];
    _quizAnswers    = [];
    _quizIndex      = 0;
    _quizSaved      = false;
    _quizSaving     = false;
    _quizInProgress = true;
    _nbShowView("quiz");
    renderQuizQuestion(_quizIndex);
  } catch (e) {
    status.textContent = "Error: " + e.message;
  } finally {
    btn.disabled = false;
  }
}
