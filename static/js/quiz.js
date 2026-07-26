// ── Generate Quiz modal ───────────────────────────────────────

// Single combined focus — every notebook quiz targets untested + weakest topics.
const _QUIZ_FOCUS_LABEL = "Untested & weakest topics";

async function openGenerateQuiz() {
  document.getElementById("nb-gen-step0").style.display = "";
  document.getElementById("nb-gen-step1").style.display = "none";
  document.getElementById("nb-gen-step2").style.display = "none";
  document.getElementById("nb-gen-modal-title").textContent = "Generate Quiz";
  document.getElementById("nb-gen-step0-status").textContent = "";
  document.getElementById("nb-quiz-modal-backdrop").style.display = "";

  // Load sources for this notebook and render checkboxes
  const listEl = document.getElementById("nb-gen-source-list");
  listEl.innerHTML = "<div class='text-muted' style='font-size:13px'>Loading…</div>";
  try {
    const sources = await api(`/api/notebooks/${_currentNotebookId}/sources`);
    if (!sources.length) {
      listEl.innerHTML = "<div class='text-muted' style='font-size:13px'>No PDFs added to this notebook yet.</div>";
      return;
    }
    listEl.innerHTML = sources.map(s => `
      <label class="nb-mode-option" style="padding:8px 12px">
        <input type="checkbox" name="nb-source-sel" value="${s.id}" checked
          style="margin-top:2px;flex-shrink:0;accent-color:var(--primary)">
        <div>
          <strong style="font-size:13px">${esc(s.title || s.filename || "PDF")}</strong>
          <span style="font-size:11px;color:var(--text-muted)">${esc(s.unit || "")}${s.has_text ? "" : " · ⚠ text not extracted yet"}</span>
        </div>
      </label>`).join("");
  } catch (e) {
    listEl.innerHTML = `<div class='text-muted' style='font-size:13px'>Error: ${e.message}</div>`;
  }
}

function nbSelectAllSources(checked) {
  document.querySelectorAll("input[name='nb-source-sel']").forEach(cb => cb.checked = checked);
}

function advanceToQuizStep1() {
  const selected = [...document.querySelectorAll("input[name='nb-source-sel']:checked")];
  if (!selected.length) {
    document.getElementById("nb-gen-step0-status").textContent = "Select at least one PDF.";
    return;
  }
  document.getElementById("nb-gen-step0").style.display = "none";
  document.getElementById("nb-gen-step1").style.display = "";
  document.getElementById("nb-gen-step1-status").textContent = "";
  document.getElementById("nb-gen-modal-title").textContent = "Generate Quiz";
}

function backToQuizStep0() {
  document.getElementById("nb-gen-step1").style.display = "none";
  document.getElementById("nb-gen-step0").style.display = "";
  document.getElementById("nb-gen-modal-title").textContent = "Generate Quiz";
}

function closeGenerateQuiz() {
  document.getElementById("nb-quiz-modal-backdrop").style.display = "none";
}

function advanceToQuizStep2() {
  const bloomType = document.querySelector("input[name='nb-quiz-bloom-type']:checked")?.value || "mixed";
  const isSplit   = bloomType === "split";

  document.getElementById("nb-gen-step1").style.display = "none";
  document.getElementById("nb-gen-step2").style.display = "";
  document.getElementById("nb-gen-modal-title").textContent = _QUIZ_FOCUS_LABEL;
  document.getElementById("nb-gen-mode-label").textContent  = _QUIZ_FOCUS_LABEL;
  document.getElementById("nb-quiz-gen-status").textContent = "";
  document.getElementById("nb-gen-confirm-btn").disabled    = false;

  // Show either single slider or split pickers
  document.getElementById("nb-count-single").style.display = isSplit ? "none" : "";
  document.getElementById("nb-count-split").style.display  = isSplit ? "" : "none";
  if (isSplit) {
    document.getElementById("nb-recall-slider").value = "10";
    document.getElementById("nb-applic-slider").value = "10";
    nbUpdateSplitCount();
  }
  // Single mode is fixed at 20 questions — nothing to initialise.
}

function backToQuizStep1() {
  document.getElementById("nb-gen-step2").style.display = "none";
  document.getElementById("nb-gen-step1").style.display = "";
  document.getElementById("nb-gen-modal-title").textContent = "Generate Quiz";
}

function nbUpdateQuizCount(val) {
  document.getElementById("nb-nq-label").textContent = val;
}

function nbUpdateSplitCount() {
  const r = parseInt(document.getElementById("nb-recall-slider").value);
  const a = parseInt(document.getElementById("nb-applic-slider").value);
  document.getElementById("nb-recall-label").textContent = r;
  document.getElementById("nb-applic-label").textContent = a;
  document.getElementById("nb-split-total").textContent  = `Total: ${r + a} questions`;
}

async function generateQuiz() {
  const bloomType  = document.querySelector("input[name='nb-quiz-bloom-type']:checked")?.value || "mixed";
  const qFormat    = document.querySelector("input[name='nb-quiz-format']:checked")?.value || "mcq";
  const status     = document.getElementById("nb-quiz-gen-status");
  const btn        = document.getElementById("nb-gen-confirm-btn");
  const isSplit    = bloomType === "split";

  // Every quiz is exactly 20 questions. (Split mode, if ever used, splits the 20.)
  let n_recall = 0, n_applic = 0;
  let n = 20;
  if (isSplit) {
    n_recall = parseInt(document.getElementById("nb-recall-slider").value);
    n_applic = parseInt(document.getElementById("nb-applic-slider").value);
    n = n_recall + n_applic;
  }

  status.textContent = isSplit
    ? `Generating ${n_recall} recall + ${n_applic} application questions in parallel…`
    : "Generating quiz with Claude… this may take 20–30 seconds.";
  btn.disabled = true;

  const selectedSourceIds = [...document.querySelectorAll("input[name='nb-source-sel']:checked")]
    .map(cb => parseInt(cb.value));

  try {
    const result = await api(`/api/notebooks/${_currentNotebookId}/generate-quiz`, {
      method: "POST",
      body: {
        n_questions: n,
        // Single combined focus: untested + weakest topics.
        modes: ["untested", "weakest"],
        bloom_type: bloomType,
        question_format: qFormat,
        source_ids: selectedSourceIds,
        // backend uses these when bloom_type=split
        recall_count: n_recall,
        application_count: n_applic,
      },
    });
    closeGenerateQuiz();
    _focusQuizTopicIds = null;
    _focusQuizUnitId   = null;
    _quizQuestions  = result.questions;
    _quizIndex      = 0;
    _quizAnswers    = [];
    _quizSaved      = false;
    _quizSaving     = false;
    _quizInProgress = true;
    _nbShowView("quiz");
    renderQuizQuestion(0);
  } catch (e) {
    status.textContent = "Error: " + e.message;
    btn.disabled = false;
  }
}

// ── Quiz view ──────────────────────────────────────────────────

function _isTrueFalse(q) {
  // T/F questions have empty option_c (MCQ questions always have content there)
  return !q.option_c || q.option_c.trim() === "";
}

function renderQuizQuestion(index) {
  const q     = _quizQuestions[index];
  const total = _quizQuestions.length;
  const pct   = Math.round((index / total) * 100);
  const isTF  = _isTrueFalse(q);

  // For T/F, only show A (True) and B (False)
  const optionLetters = isTF ? ["A", "B"] : ["A", "B", "C", "D"];
  const optionLabels  = isTF ? { A: "True", B: "False" } : {};

  const bloomBadge = q.bloom_level
    ? `<span class="quiz-bloom-badge quiz-bloom-${q.bloom_level}">${q.bloom_level}</span>`
    : "";

  const typeBadge = isTF
    ? `<span class="quiz-type-badge">T / F</span>`
    : "";

  const el = document.getElementById(_quizViewId);
  el.innerHTML = `
    <div class="quiz-progress-bar-wrap">
      <div class="quiz-progress-bar" style="width:${pct}%"></div>
    </div>
    <div class="quiz-counter">
      <span>Question ${index + 1} of ${total} ${typeBadge}${bloomBadge}</span>
      ${_quizEndConfirming
        ? `<span style="display:flex;align-items:center;gap:6px">
             <span style="font-size:11px;color:var(--text-muted)">End quiz?</span>
             <button class="btn btn-ghost" style="font-size:11px;padding:2px 8px;color:var(--red)" onclick="confirmEndQuiz()">Yes</button>
             <button class="btn btn-ghost" style="font-size:11px;padding:2px 8px" onclick="cancelEndQuiz()">Cancel</button>
           </span>`
        : `<button class="btn btn-ghost quiz-end-btn" onclick="requestEndQuiz()" title="End quiz">✕ End Quiz</button>`
      }
    </div>
    <div class="quiz-question-text">${renderChem(q.text)}</div>
    <div id="quiz-options" class="${isTF ? "quiz-options-tf" : ""}">
      ${optionLetters.map(letter => `
        <button class="quiz-option-btn${isTF ? " quiz-tf-btn" : ""}" id="quiz-opt-${letter}" onclick="selectQuizAnswer('${letter}')">
          ${isTF
            ? `<span class="opt-tf-label">${optionLabels[letter]}</span>`
            : `<span class="opt-letter">${letter}</span><span>${renderChem(q["option_" + letter.toLowerCase()])}</span>`
          }
        </button>
      `).join("")}
    </div>
    <div class="quiz-not-sure-row">
      <button class="quiz-not-sure-btn" id="quiz-opt-unsure" onclick="selectQuizAnswer('?')">
        I'm not sure
      </button>
    </div>
    <div id="quiz-explanation" class="quiz-explanation" style="display:none"></div>
    <div class="quiz-nav">
      <button class="btn btn-primary" id="quiz-next-btn" onclick="nextQuizQuestion()" disabled>
        ${index + 1 < total ? "Next →" : "See Results"}
      </button>
    </div>
  `;
}

function selectQuizAnswer(answer) {
  const q       = _quizQuestions[_quizIndex];
  const correct = q.correct_answer;
  const letters = _isTrueFalse(q) ? ["A","B"] : ["A","B","C","D"];

  // Disable all option buttons and apply colour coding
  letters.forEach(letter => {
    const btn = document.getElementById(`quiz-opt-${letter}`);
    if (!btn) return;
    btn.disabled = true;
    if (answer !== "?" && letter === answer && answer === correct) {
      btn.classList.add("correct");
    } else if (answer !== "?" && letter === answer && answer !== correct) {
      btn.classList.add("wrong");
    } else if (letter === correct) {
      btn.classList.add("reveal-correct");
    }
  });

  // Handle "I'm not sure" button state
  const unsureBtn = document.getElementById("quiz-opt-unsure");
  if (unsureBtn) {
    unsureBtn.disabled = true;
    if (answer === "?") unsureBtn.classList.add("quiz-not-sure-selected");
  }

  // Show explanation
  const expEl = document.getElementById("quiz-explanation");
  expEl.style.display = "";
  expEl.innerHTML = renderChem(q.explanation || "");

  // Enable next button
  document.getElementById("quiz-next-btn").disabled = false;

  // Record answer — "?" is treated as wrong (no letter matches correct_answer)
  _quizAnswers[_quizIndex] = answer;
}

function nextQuizQuestion() {
  _quizIndex++;
  if (_quizIndex >= _quizQuestions.length) {
    renderQuizResults();
  } else {
    renderQuizQuestion(_quizIndex);
  }
}

function renderQuizResults() {
  const total    = _quizQuestions.length;
  const notSure  = _quizAnswers.filter(a => a === "?").length;
  const correct  = _quizAnswers.filter((a, i) => a === _quizQuestions[i].correct_answer).length;
  const wrong    = total - correct - notSure;
  const pct      = total ? Math.round((correct / total) * 100) : 0;

  // Bloom breakdown
  const bloom = {};
  _quizQuestions.forEach((q, i) => {
    const level = q.bloom_level || "recall";
    if (!bloom[level]) bloom[level] = { total: 0, correct: 0 };
    bloom[level].total++;
    if (_quizAnswers[i] === q.correct_answer) bloom[level].correct++;
  });

  const bloomHTML = Object.entries(bloom).map(([level, data]) =>
    `<div class="quiz-bloom-pill">${level}: ${data.correct}/${data.total}</div>`
  ).join("");

  const notSureHTML = notSure > 0
    ? `<div class="quiz-results-not-sure">⚑ ${notSure} marked "not sure" — flagged for review</div>`
    : "";

  const isMistakes = _quizMode === "mistakes";
  const backBtn = isMistakes
    ? `<button class="btn btn-ghost" onclick="closeMistakesQuiz()">← Back to Mistakes</button>`
    : `<button class="btn btn-ghost" onclick="closeNotebook()">← Back to Notebooks</button>`;

  const el = document.getElementById(_quizViewId);
  el.innerHTML = `
    <div class="quiz-results">
      <div class="quiz-results-score">${pct}%</div>
      <div class="quiz-results-label">${correct} correct · ${wrong} wrong · ${notSure} not sure</div>
      <div class="quiz-bloom-breakdown">${bloomHTML}</div>
      ${notSureHTML}
      <div class="quiz-results-actions">
        <button id="quiz-save-btn" class="btn btn-primary" onclick="submitQuiz()" disabled>Saving…</button>
        <button class="btn btn-ghost" onclick="retakeQuiz()">Retake</button>
        ${backBtn}
      </div>
      <div id="quiz-submit-status" class="text-muted" style="margin-top:12px;font-size:13px"></div>
    </div>
  `;

  // Auto-save the moment the quiz finishes, so ALL performance stats update without
  // the student having to remember to click a button.
  submitQuiz();
}

async function submitQuiz() {
  if (_quizMode === "mistakes") return submitMistakesQuiz();

  const statusEl = document.getElementById("quiz-submit-status");
  if (!statusEl) return;

  if (!_currentNotebookId) {
    statusEl.textContent = "No notebook context — cannot save this quiz.";
    return;
  }

  // Guard against double-save (auto-save on finish + a manual button click).
  if (_quizSaved || _quizSaving) return;
  _quizSaving = true;

  const saveBtn = document.getElementById("quiz-save-btn");
  if (saveBtn) { saveBtn.disabled = true; saveBtn.textContent = "Saving…"; }
  statusEl.textContent = "Saving your results…";

  const now = new Date();
  const sessionName = `${_currentNotebook?.name || "Notebook"} Quiz — ${now.toLocaleDateString()}`;

  // Record the actual answer; an unanswered/"not sure" question is "?" → counted as
  // wrong (it must NOT default to the correct answer, which would fake the accuracy).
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
    const result = await api("/api/notebooks/submit-quiz", {
      method: "POST",
      body: {
        notebook_id:             _currentNotebookId,
        session_name:            sessionName,
        questions_with_answers,
        unit_id:                 _focusQuizUnitId || _activeUnitId || null,
      },
    });
    _quizSaved      = true;
    _quizInProgress = false;
    statusEl.textContent = `Saved to performance ✓  Session #${result.session_id} — ${result.correct}/${result.total} correct. Your topic stats are updated.`;
    if (saveBtn) { saveBtn.disabled = true; saveBtn.textContent = "Saved ✓"; }

    // Auto-check focus topics as done in Today
    if (_focusQuizTopicIds && _focusQuizTopicIds.length && _focusQuizUnitId) {
      try {
        await api("/api/daily-focus/check-bulk", {
          method: "POST",
          body: { unit_id: _focusQuizUnitId, minor_topic_ids: _focusQuizTopicIds },
        });
        statusEl.textContent += " Focus topics marked done in Today ✓";
        _focusQuizTopicIds = null;
        _focusQuizUnitId   = null;
      } catch (_) { /* non-fatal */ }
    }
  } catch (e) {
    statusEl.textContent = "Couldn't save automatically: " + e.message + " — click Retry to save.";
    if (saveBtn) { saveBtn.disabled = false; saveBtn.textContent = "Retry save"; }
  } finally {
    _quizSaving = false;
  }
}

function retakeQuiz() {
  _quizIndex   = 0;
  _quizAnswers = [];
  _quizSaved   = false;
  _quizSaving  = false;
  if (_quizMode === "mistakes") _mistakesShowView("quiz");
  else _nbShowView("quiz");
  renderQuizQuestion(0);
}

function requestEndQuiz() {
  _quizEndConfirming = true;
  renderQuizQuestion(_quizIndex);
}

function cancelEndQuiz() {
  _quizEndConfirming = false;
  renderQuizQuestion(_quizIndex);
}

function confirmEndQuiz() {
  _quizEndConfirming = false;
  _quizInProgress    = false;
  _quizQuestions     = [];
  _quizAnswers       = [];
  _quizIndex         = 0;
  _focusQuizTopicIds = null;
  _focusQuizUnitId   = null;
  if (_quizMode === "mistakes") {
    closeMistakesQuiz();
    return;
  }
  _currentNotebookId = null;
  _currentNotebook   = null;
  _nbShowView("list");
  loadNotebooks();
}
