// ── Units ─────────────────────────────────────────────────────────────────────

async function loadUnitSwitcher() {
  _units = await api("/api/units");
  const sel = document.getElementById("unit-switcher");
  if (!sel) return;
  sel.innerHTML = _units.map(u =>
    `<option value="${u.id}">${esc(u.name)}</option>`
  ).join("");
  // Restore or default to first unit
  if (!_activeUnitId && _units.length) {
    _activeUnitId = _units[0].id;
    localStorage.setItem("activeUnitId", _activeUnitId);
  }
  if (_activeUnitId) sel.value = _activeUnitId;
  _updateExamCountdown();
  // Also populate the settings panel unit picker
  const settingsSel = document.getElementById("settings-unit-sel");
  if (settingsSel) {
    settingsSel.innerHTML = _units.map(u =>
      `<option value="${u.id}">${esc(u.name)}</option>`
    ).join("");
    if (_activeUnitId) settingsSel.value = _activeUnitId;
  }
}

function switchUnit(unitId) {
  _activeUnitId = parseInt(unitId) || null;
  localStorage.setItem("activeUnitId", _activeUnitId);
  // Clear session focus so it re-selects from the new unit's data
  _selectedFocusTopics = [];
  _focusPlannerData    = null;
  // Update page subtitle where it shows unit name
  _updateUnitSubtitles();
  _updateExamCountdown();
  // Reload current page content
  const page = localStorage.getItem("activePage") || "today";
  pages[page]?.load();
}

function getActiveUnit() {
  return _units.find(u => u.id === _activeUnitId) || null;
}

// Exam countdown chip in the unit switcher bar. Hidden when the active unit has
// no exam date (or it has passed); amber inside 14 days, red inside 7.
function _updateExamCountdown() {
  const chip = document.getElementById("unit-exam-countdown");
  if (!chip) return;
  const unit = getActiveUnit();
  const examDate = unit && unit.exam_date;
  if (!examDate) { chip.style.display = "none"; return; }
  const days = Math.ceil((new Date(examDate + "T00:00:00") - new Date()) / 86400000);
  if (days < 0) { chip.style.display = "none"; return; }
  chip.textContent = days === 0 ? "exam today" : `exam in ${days}d`;
  chip.className = "unit-exam-chip" +
    (days <= 7 ? " unit-exam-chip--red" : days <= 14 ? " unit-exam-chip--amber" : "");
  chip.style.display = "";
}

function _updateUnitSubtitles() {
  const unit = getActiveUnit();
  const name = unit ? unit.name : "";
  const plannerSub = document.querySelector("#page-planner .page-sub");
  if (plannerSub) plannerSub.textContent = `${name ? name + " — " : ""}Today's prioritised tasks from your lecture PDFs and Google Calendar.`;
  const nbSub = document.querySelector("#page-notebooks .page-sub");
  if (nbSub) nbSub.textContent = unit ? `${name} notebooks` : "All notebooks";
}

// ── Subjects (shared) ─────────────────────────────────────────────────────────

async function fetchSubjects({ allUnits = false, unitId = null } = {}) {
  const uid = unitId ?? (allUnits ? null : _activeUnitId);
  const params = uid ? `?unit_id=${uid}` : "";
  subjects = await api(`/api/subjects${params}`);
}

function populateSubjectSelect(el, includeAll = true) {
  const val = el.value;
  el.innerHTML = includeAll ? '<option value="">All subjects</option>' : '<option value="">Select subject</option>';
  subjects.forEach(s => {
    const o = document.createElement("option");
    o.value = s.id;
    const unit = _units.find(u => u.id === s.unit_id);
    o.textContent = unit ? `${unit.name} › ${s.name}` : s.name;
    el.appendChild(o);
  });
  if (val) el.value = val;
}

async function populateTopicSelect(el, subjectId, includeAll = true) {
  const val = el.value;
  el.innerHTML = includeAll ? '<option value="">All topics</option>' : '<option value="">Select topic</option>';
  if (!subjectId) return;
  const topics = await api(`/api/subjects/${subjectId}/topics`);
  topics.forEach(t => {
    const o = document.createElement("option");
    o.value = t.id;
    o.textContent = t.name;
    el.appendChild(o);
  });
  if (val) el.value = val;
}


async function generateBrief() {
  const contentEl = document.getElementById("brief-content");
  contentEl.innerHTML = '<div class="empty"><strong>Generating...</strong></div>';

  const brief = await api("/api/dashboard/today-brief");
  currentBrief = brief;

  const bloomMessages = {
    recall:      "You're missing foundational recall questions. Solidify the core knowledge before applying it.",
    application: "Application questions are the gap. Practise using concepts in real scenarios, not just defining them.",
    integration: "Integration is the weak spot. Focus on cross-topic questions connecting multiple systems.",
  };

  let html = "";

  // ── Bloom's weak point
  if (brief.worst_bloom) {
    const bData = brief.bloom_summary[brief.worst_bloom];
    html += `
      <div class="brief-section">
        <div class="brief-section-label">Bloom's Weak Point</div>
        <div class="bloom-alert ${brief.worst_bloom}">
          <div class="bloom-alert-left">
            <div class="bloom-alert-level">${cap(brief.worst_bloom)}</div>
            <div class="bloom-alert-pct">${bData.accuracy}%</div>
          </div>
          <div class="bloom-alert-msg">${bloomMessages[brief.worst_bloom] || ""}</div>
        </div>
      </div>`;
  }

  // ── Top 3 outcomes
  if (brief.top3.length) {
    html += `<div class="brief-section"><div class="brief-section-label">Top ${brief.top3.length} Outcomes to Focus On</div>`;
    html += brief.top3.map((o, i) => {
      const before   = o.before_rating;
      const accClass = o.accuracy >= 75 ? "acc-good" : o.accuracy >= 50 ? "acc-mid" : "acc-bad";
      const confText = before
        ? `Conf: ${((before.mechanism + before.structure) / 2).toFixed(1)}/5`
        : "No self-rating";
      const overdueText = o.overdue_by > 0 ? ` · ${o.overdue_by}d overdue` : "";

      return `
        <div class="brief-outcome-card">
          <div class="brief-outcome-rank">#${i + 1}</div>
          <div class="brief-outcome-body">
            <div class="brief-outcome-name">${esc(o.name)}</div>
            <div class="brief-outcome-meta">
              <span class="badge ${o.bloom_level}">${cap(o.bloom_level)}</span>
              <span class="acc-pill ${accClass}">${o.accuracy}%</span>
              <span class="text-muted">${esc(o.subject_name)} › ${esc(o.topic_name)}</span>
              <span class="text-muted">${confText}${overdueText}</span>
            </div>
            <div class="brief-outcome-summary">${esc(o.summary_line)}</div>
          </div>
        </div>`;
    }).join("");
    html += `</div>`;
  }

  // ── Session prompt
  html += `
    <div class="brief-section">
      <div class="brief-section-label">Session Prompt — paste into Claude</div>
      <div class="brief-prompt-wrap">
        <pre class="brief-prompt-text">${esc(brief.session_prompt)}</pre>
        <div class="brief-prompt-actions">
          <button class="btn btn-ghost" onclick="copyPrompt()">Copy to Clipboard</button>
        </div>
      </div>
    </div>`;

  html += `<div class="text-muted" style="margin-top:4px;text-align:right">Generated ${esc(brief.generated_at)}</div>`;

  contentEl.innerHTML = html;
  document.getElementById("export-btn").style.display = "inline-flex";
}

function copyPrompt() {
  if (!currentBrief) return;
  navigator.clipboard.writeText(currentBrief.session_prompt).then(() => {
    const btn = document.querySelector(".brief-prompt-actions .btn");
    const orig = btn.textContent;
    btn.textContent = "Copied!";
    setTimeout(() => { btn.textContent = orig; }, 2000);
  });
}

function exportBrief() {
  if (!currentBrief) return;
  const b = currentBrief;
  const dash = "─".repeat(52);

  const lines = [
    `STUDY BRIEF — ${b.generated_at}`,
    `${b.total_outcomes_scored} outcome(s) scored`,
    "",
  ];

  if (b.worst_bloom) {
    const acc = b.bloom_summary[b.worst_bloom].accuracy;
    lines.push("BLOOM'S WEAK POINT", `${cap(b.worst_bloom)} — ${acc}% accuracy`, "");
  }

  if (b.top3.length) {
    lines.push(`TOP ${b.top3.length} OUTCOMES`);
    b.top3.forEach((o, i) => {
      const before     = o.before_rating;
      const confStr    = before ? ` | Conf: ${((before.mechanism + before.structure) / 2).toFixed(1)}/5` : "";
      const overdueStr = o.overdue_by > 0 ? ` | ${o.overdue_by}d overdue` : "";
      lines.push(
        `${i + 1}. ${o.name}`,
        `   ${o.subject_name} › ${o.topic_name} | Quiz: ${o.accuracy}%${confStr}${overdueStr}`,
        `   → ${o.summary_line}`,
        ""
      );
    });
  }

  lines.push("SESSION PROMPT (paste into Claude)", dash, b.session_prompt, dash);

  const blob = new Blob([lines.join("\n")], { type: "text/plain" });
  const url  = URL.createObjectURL(blob);
  const a    = Object.assign(document.createElement("a"), {
    href: url, download: `study-brief-${new Date().toISOString().slice(0, 10)}.txt`,
  });
  a.click();
  URL.revokeObjectURL(url);
}
