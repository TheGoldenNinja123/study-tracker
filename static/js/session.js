// ── Study Session (merged Today's Brief + Focus Planner) ─────────────────────

function _saveFocusSelection() {
  const today  = todayAEST();
  const unitId = _activeUnitId || "all";
  localStorage.setItem(`focus_selection_${unitId}_${today}`, JSON.stringify(_selectedFocusTopics));
}

function _loadSavedFocusSelection() {
  const today  = todayAEST();
  const unitId = _activeUnitId || "all";
  try {
    const raw = localStorage.getItem(`focus_selection_${unitId}_${today}`);
    return raw ? JSON.parse(raw) : null;
  } catch { return null; }
}

async function loadSession() {
  // Always clear stale planner data — loadFocusPlanner will re-fetch for the active unit
  _focusPlannerData = null;

  // Restore today's saved selection for this unit (e.g. after a page refresh)
  const saved = _loadSavedFocusSelection();
  if (saved && saved.length > 0) {
    _selectedFocusTopics = saved;
  } else {
    _selectedFocusTopics = [];
    // First load of today — seed from Today's review items
    try {
      const todayData = await api("/api/today");
      const reviewItems = (todayData.items || []).filter(i => i.type === "review");
      if (reviewItems.length > 0) {
        _selectedFocusTopics = reviewItems.map(i => ({
          id:           i.topicId,
          name:         i.topicName,
          outcome_name: i.outcomeName,
          subject_name: i.subjectName,
          topic_name:   i.topicName,
          bloom_level:  null,
          accuracy:     null,
        }));
      }
    } catch (_) {}
  }

  await loadFocusPlanner();  // fetches fresh data for _activeUnitId, enriches + fills slots
  await renderReviewQueue();
}

// ── Review Queue (spaced repetition) ──────────────────────────────────────────

let _rqDueTopics = [];  // due list from the last renderReviewQueue, most overdue first

// The spaced-rep counterpart of Session Focus: instead of picking topics by
// quiz accuracy, quiz the 3 most-overdue due topics. Reuses the focus-quiz
// generator and quiz view; submitting grades the reviews automatically.
async function generateReviewQuiz() {
  if (!_rqDueTopics.length) { alert("Nothing is due for review."); return; }
  if (!_activeUnitId)       { alert("No unit selected."); return; }

  const status = document.getElementById("rq-status");
  const btn    = document.getElementById("rq-quiz-btn");
  const picked = _rqDueTopics.slice(0, 3);
  if (status) status.textContent =
    `Generating review quiz on: ${picked.map(t => t.name).join(", ")}…`;
  if (btn) btn.disabled = true;

  try {
    const result = await api("/api/session/focus-quiz", {
      method: "POST",
      body: {
        unit_id:         _activeUnitId,
        minor_topic_ids: picked.map(t => t.id),
        n_questions:     20,
        question_format: "mcq",
      },
    });
    if (!result.questions || !result.questions.length) {
      if (status) status.textContent = "No questions generated. Try again.";
      return;
    }
    if (status) status.textContent = "";
    _launchQuizFromResult(result, picked.map(t => t.id));
  } catch (e) {
    if (status) status.textContent = "Error: " + e.message;
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function renderReviewQueue() {
  const chipsEl    = document.getElementById("rq-chips");
  const timelineEl = document.getElementById("rq-timeline");
  const listEl     = document.getElementById("rq-due-list");
  if (!chipsEl || !timelineEl || !listEl) return;
  try {
    const unitParam = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
    const data = await api(`/api/reviews/schedule${unitParam}`);
    const due = data.due || [];
    const upcoming = data.upcoming || [];
    const week = upcoming.slice(0, 7).reduce((n, d) => n + d.count, 0);

    _rqDueTopics = due;
    const actions = document.getElementById("rq-actions");
    if (actions) actions.style.display = due.length ? "" : "none";

    const examChip = data.compression_active
      ? `<span class="rq-chip rq-chip--exam">⚡ exam in ${data.days_to_exam}d — reviews compressed</span>`
      : "";
    chipsEl.innerHTML = `
      <span class="rq-chip rq-chip--due">${due.length} due now</span>
      <span class="rq-chip rq-chip--week">${week} next 7 days</span>
      <span class="rq-chip rq-chip--total">${data.total_scheduled} scheduled</span>${examChip}`;

    // Timeline: "Now" bar (overdue) + one bar per upcoming day. The exam day
    // (when it falls inside the window) is marked red.
    const days = [{ label: "Now", count: due.length, cls: "rq-bar--due", labelCls: "" }].concat(
      upcoming.map(d => {
        const dt = new Date(d.date + "T00:00:00");
        const isExam = data.exam_date === d.date;
        return { label: isExam ? "EXAM" : "SMTWTFS"[dt.getDay()], count: d.count,
                 cls: isExam ? "rq-bar--exam" : "", labelCls: isExam ? "rq-day-label--exam" : "" };
      }));
    const max = Math.max(1, ...days.map(d => d.count));
    timelineEl.innerHTML = days.map(d => `
      <div class="rq-day" title="${d.count} review${d.count === 1 ? "" : "s"}">
        <div class="rq-count">${d.count || ""}</div>
        <div class="rq-bar ${d.cls}" style="height:${Math.max(d.count ? 6 : 2, Math.round(d.count / max * 48))}px"></div>
        <div class="rq-day-label ${d.labelCls || ""}">${d.label}</div>
      </div>`).join("");

    if (!due.length) {
      listEl.innerHTML = `<div class="empty">Nothing due — your mastered topics are holding. 🎉</div>`;
      return;
    }
    listEl.innerHTML = due.slice(0, 10).map(r => {
      const sub = [r.subject_name, r.topic_name].filter(Boolean).join(" · ");
      const overdue = r.days_overdue > 0 ? `${r.days_overdue}d overdue` : "due today";
      return `
        <div class="wt-row">
          <span class="wt-tier wt-tier--due">Due</span>
          <div class="wt-main">
            <div class="wt-name">${esc(r.name)}</div>
            ${sub ? `<div class="wt-sub">${esc(sub)}</div>` : ""}
          </div>
          <span class="wt-sub">${overdue}</span>
          <span class="wt-count">${r.review_count ? `review ${r.review_count + 1}` : "1st review"}</span>
        </div>`;
    }).join("") + (due.length > 10
      ? `<div class="wt-sub" style="padding:6px 0">…and ${due.length - 10} more — they'll flow into your quizzes automatically</div>`
      : "");
  } catch (e) {
    listEl.innerHTML = `<div class="empty">Error: ${esc(e.message)}</div>`;
  }
}

// ── Performance (merged Bloom's Breakdown + Outcome Mapping) ──────────────────

async function loadPerformance() {
  await fetchSubjects();
  populateSubjectSelect(document.getElementById("perf-subject"), true);
  await loadBloom();
  await renderPerfCharts();
  await renderWeakestTopics();
  await renderUntestedTopics();
  await renderMapping();
  await renderNotebookSessions();
}

// Collapse / expand a Performance section card.
function togglePerfSection(cardId) {
  document.getElementById(cardId)?.classList.toggle("collapsed");
}

// Build the subject/topic/unit query string shared by the Performance topic lists.
function _perfFilterParams() {
  const subjectId = document.getElementById("perf-subject")?.value || null;
  const topicId   = document.getElementById("perf-topic")?.value   || null;
  const p = new URLSearchParams();
  if (subjectId) p.set("subject_id", subjectId);
  if (topicId)   p.set("topic_id",   topicId);
  if (_activeUnitId) p.set("unit_id", _activeUnitId);
  const qs = p.toString();
  return qs ? `?${qs}` : "";
}

async function renderWeakestTopics() {
  const el = document.getElementById("weakest-topics-list");
  if (!el) return;
  try {
    const rows = await api(`/api/performance/weakest-topics${_perfFilterParams()}`);
    if (!rows.length) {
      el.innerHTML = `<div class="empty">No quiz history yet — answer some questions to surface your weakest topics.</div>`;
      return;
    }
    const TIER = {
      weak:     { label: "Weak",     cls: "wt-tier--weak" },
      building: { label: "Building", cls: "wt-tier--building" },
      strong:   { label: "Strong",   cls: "wt-tier--strong" },
      mastered: { label: "Mastered", cls: "wt-tier--mastered" },
    };
    const dueCount = rows.filter(r => r.due).length;
    const dueHeader = dueCount
      ? `<div class="wt-due-header">${dueCount} topic${dueCount === 1 ? "" : "s"} due for review</div>`
      : "";
    el.innerHTML = dueHeader + rows.map((r, i) => {
      const acc = r.accuracy == null ? "—" : `${r.accuracy}%`;
      const cls = r.accuracy == null ? "" : (r.accuracy < 50 ? "wt-acc--bad" : (r.accuracy < 70 ? "wt-acc--warn" : "wt-acc--ok"));
      const sub = [r.subject_name, r.topic_name].filter(Boolean).join(" · ");
      const t   = TIER[r.tier] || { label: r.tier || "", cls: "" };
      const dueBadge = r.due ? ` <span class="wt-tier wt-tier--due">Due</span>` : "";
      // Building topics show progress toward the 10-question mastery bar.
      const countLabel = r.tier === "building"
        ? `${r.question_count}/10 Q`
        : `${r.question_count} Q`;
      return `
        <div class="wt-row">
          <span class="wt-rank">${i + 1}</span>
          <div class="wt-main">
            <div class="wt-name">${esc(r.name)} <span class="wt-tier ${t.cls}">${t.label}</span>${dueBadge}</div>
            ${sub ? `<div class="wt-sub">${esc(sub)}</div>` : ""}
          </div>
          <span class="wt-acc ${cls}">${acc}</span>
          <span class="wt-count">${countLabel}</span>
        </div>`;
    }).join("");
  } catch (e) {
    el.innerHTML = `<div class="empty">Error: ${esc(e.message)}</div>`;
  }
}

async function renderUntestedTopics() {
  const el = document.getElementById("untested-topics-list");
  if (!el) return;
  try {
    const rows = await api(`/api/performance/untested-topics${_perfFilterParams()}`);
    if (!rows.length) {
      el.innerHTML = `<div class="empty">Every micro-topic in scope has been quizzed at least once. 🎉</div>`;
      return;
    }
    el.innerHTML = rows.map((r, i) => {
      const sub = [r.subject_name, r.topic_name].filter(Boolean).join(" · ");
      return `
        <div class="wt-row">
          <span class="wt-rank">${i + 1}</span>
          <div class="wt-main">
            <div class="wt-name">${esc(r.name)}</div>
            ${sub ? `<div class="wt-sub">${esc(sub)}</div>` : ""}
          </div>
          <span class="wt-count wt-untested">untested</span>
        </div>`;
    }).join("");
  } catch (e) {
    el.innerHTML = `<div class="empty">Error: ${esc(e.message)}</div>`;
  }
}

// ── Focus Planner ─────────────────────────────────────────────────────────────

let _focusOverviewText = "";
let _focusSubjectPrompts = [];

function renderFpOverview(data) {
  const el = document.getElementById("fp-overview-prompt");
  if (!el) return;

  const c = data.counts;
  const today = new Date().toLocaleDateString("en-AU", { weekday: "long", day: "numeric", month: "long" });

  const statDefs = [
    { label: "Critical",       val: c.critical,  cls: c.critical  ? "fp-ov-stat--critical" : "" },
    { label: "Quiz Weak",      val: c.quiz_weak, cls: c.quiz_weak ? "fp-ov-stat--quiz"     : "" },
    { label: "Untested",       val: c.untested,  cls: ""                                        },
    { label: "Overdue",        val: c.overdue,   cls: c.overdue   ? "fp-ov-stat--overdue"  : "" },
  ];

  const statsHtml = statDefs.map(s => `
    <div class="fp-ov-stat ${s.cls}">
      <div class="fp-ov-val">${s.val}</div>
      <div class="fp-ov-label">${s.label}</div>
    </div>`).join("");

  const subjectsHtml = data.subject_prompts.map(sp => {
    const sc = sp.counts;
    const chips = [
      sc.critical  ? `<span class="fp-badge fp-badge--critical">${sc.critical} critical</span>`   : "",
      sc.quiz_weak ? `<span class="fp-badge fp-badge--quiz">${sc.quiz_weak} quiz weak</span>`     : "",
      sc.untested  ? `<span class="fp-badge fp-badge--untested">${sc.untested} untested</span>`   : "",
    ].filter(Boolean).join("");
    if (!chips) return "";
    return `
      <div class="fp-ov-subject">
        <span class="fp-ov-subject-name">${esc(sp.subject)}</span>
        <div class="fp-ov-chips">${chips}</div>
      </div>`;
  }).filter(Boolean).join("");

  el.innerHTML = `
    <div class="fp-ov-date">${today}</div>
    <div class="fp-ov-stats">${statsHtml}</div>
    ${subjectsHtml ? `<div class="fp-ov-subjects">${subjectsHtml}</div>` : ""}
  `;
}

async function loadFocusPlanner() {

  let data;
  try {
    data = await api(`/api/dashboard/focus-planner${_activeUnitId ? "?unit_id=" + _activeUnitId : ""}`);
  } catch (e) {
    document.getElementById("fp-outcomes").innerHTML =
      `<div class="empty">Error: ${esc(e.message)}</div>`;
    return;
  }

  _focusPlannerData    = data;
  _focusOverviewText   = data.overview_prompt;
  _focusSubjectPrompts = data.subject_prompts;

  // Stat row

  const stats = [
    { label: "Critical",  val: data.counts.critical,  cls: "fp-stat--critical" },
    { label: "Quiz Weak", val: data.counts.quiz_weak, cls: "fp-stat--quiz" },
    { label: "Overdue",   val: data.counts.overdue,   cls: "fp-stat--overdue" },
    { label: "Untested",  val: data.counts.untested,  cls: "fp-stat--untested" },
  ];
  document.getElementById("fp-stats").innerHTML = stats.map(s => `
    <div class="fp-stat-card ${s.cls}">
      <div class="fp-stat-val">${s.val}</div>
      <div class="fp-stat-label">${s.label}</div>
    </div>
  `).join("");

  // Merge all sections, grouping by name+topic into one card per logical outcome
  const SECTION_DEFS = [
    { outcomes: data.critical,  label: "Critical",   badge: "fp-badge--critical" },
    { outcomes: data.quiz_weak, label: "Quiz Weak",  badge: "fp-badge--quiz" },
    { outcomes: data.untested,  label: "Untested",   badge: "fp-badge--untested" },
  ];

  const groupMap = {}; // key: "topic_id:name" → { meta, bloomMap, tags }
  const groupOrder = [];

  for (const sec of SECTION_DEFS) {
    for (const o of sec.outcomes) {
      const key = `${o.topic_id}:${o.name}`;
      if (!groupMap[key]) {
        groupMap[key] = {
          name: o.name, topic_id: o.topic_id,
          subject_name: o.subject_name, topic_name: o.topic_name,
          bloomMap: {}, // bloom_level → outcome record
          tags: new Map(),
        };
        groupOrder.push(key);
      }
      const g = groupMap[key];
      g.bloomMap[o.bloom_level] = o;
      if (!g.tags.has(sec.label)) g.tags.set(sec.label, sec.badge);
    }
  }

  await autoSelectFocusFromData(data);
  // After auto-selection, commit to Today's list if not yet saved for today + unit
  if (_activeUnitId) await _saveDailyFocusIfNew();
}

// Save today's focus to DB (only if no entry exists yet for today + unit)
async function _saveDailyFocusIfNew() {
  if (!_activeUnitId || !_selectedFocusTopics.length) return;
  try {
    await api("/api/daily-focus/set", {
      method: "POST",
      body: {
        unit_id:         _activeUnitId,
        minor_topic_ids: _selectedFocusTopics.map(t => t.id),
        force:           false,   // won't overwrite if already set today
      }
    });
  } catch (_) {}
}

// Explicitly update Today's focus with current selection (called by "Set Today's Focus")
async function saveDailyFocusNow() {
  if (!_activeUnitId || !_selectedFocusTopics.length) {
    alert("Select at least one topic first.");
    return;
  }
  await api("/api/daily-focus/set", {
    method: "POST",
    body: {
      unit_id:         _activeUnitId,
      minor_topic_ids: _selectedFocusTopics.map(t => t.id),
      force:           true,   // always overwrite
    }
  });
  const btn = document.getElementById("save-focus-btn");
  if (btn) { btn.textContent = "Saved ✓"; setTimeout(() => { btn.textContent = "Set Today's Focus"; }, 1800); }
}

async function refreshFocusPrompts() {
  document.getElementById("fp-overview-prompt").textContent = "Regenerating…";
  let data;
  try {
    data = await api(`/api/dashboard/focus-planner${_activeUnitId ? "?unit_id=" + _activeUnitId : ""}`);
  } catch (e) {
    document.getElementById("fp-overview-prompt").textContent = `Error: ${e.message}`;
    return;
  }

  _focusOverviewText   = data.overview_prompt;
  _focusSubjectPrompts = data.subject_prompts;
  renderFpOverview(data);

  // Update existing subject prompt text elements (keep open/closed state)
  data.subject_prompts.forEach((sp, i) => {
    const el = document.getElementById(`fp-subj-${i}`);
    if (el) el.textContent = sp.prompt;
    _focusSubjectPrompts[i] = sp;
  });
}

function renderFpMtRow(mt) {
  const hasPct  = mt.accuracy != null;
  const acc     = hasPct ? `${mt.accuracy}%` : "untested";
  const pillColor = hasPct ? pctColor(mt.accuracy) : "";
  const bs      = mt.bloom_stats || {};

  const bloomBars = ["recall", "application", "integration"].map(bl => {
    const s = bs[bl] || { total: 0, correct: 0 };
    if (!s.total) return "";
    const pct   = Math.round(s.correct / s.total * 100);
    const color = pctColor(pct);
    return `
      <div class="fp-bloom-bar-row">
        <span class="badge ${bl} fp-bloom-bar-label">${cap(bl)}</span>
        <div class="fp-bar-track">
          <div class="fp-bar-fill" style="width:${pct}%;background:${color}"></div>
        </div>
        <span class="fp-bar-stat">${s.correct}/${s.total}</span>
      </div>`;
  }).filter(Boolean).join("");

  const hasDetail = !!bloomBars;
  return `
    <div class="fp-mt-item">
      <div class="fp-mt-header" ${hasDetail ? 'onclick="toggleFpMinorTopic(this)"' : ''}>
        <span class="fp-mt-name">${esc(mt.name)}</span>
        <span class="fp-mt-pills">
          <span class="fp-mt-pill" style="${pillColor ? `background:${pillColor};color:#fff;border-color:transparent` : ''}">${acc}</span>
          ${hasDetail ? '<span class="fp-bloom-chevron">▶</span>' : ''}
        </span>
      </div>
      ${hasDetail ? `<div class="fp-mt-bloom-body">${bloomBars}</div>` : ''}
    </div>`;
}

function renderFpOutcomeGroup({ name, subject_name, topic_name, bloomMap, tags }) {
  const tagHtml = [...tags.entries()].map(([label, badge]) =>
    `<span class="fp-badge ${badge}">${label}</span>`
  ).join("");

  // Collect unique weak minor topics across all bloom variants
  const seenMtIds = new Set();
  const weakMts = [];
  for (const bl of ["recall", "application", "integration"]) {
    const o = bloomMap[bl];
    if (!o) continue;
    for (const mt of (o.minor_topics || [])) {
      if (seenMtIds.has(mt.id)) continue;
      const weak = (mt.accuracy != null && mt.accuracy < 65) ||
                    mt.question_count === 0;
      if (weak) { seenMtIds.add(mt.id); weakMts.push(mt); }
    }
  }

  const hasBody = weakMts.length > 0;
  const rows = weakMts.map(renderFpMtRow).join("");

  return `
    <div class="fp-outcome-card">
      <div class="fp-outcome-top" ${hasBody ? 'onclick="toggleFpOutcome(this)"' : ''}>
        <div class="fp-outcome-info">
          <div class="fp-outcome-name">${esc(name)}</div>
          <div class="fp-outcome-breadcrumb">${esc(subject_name)} › ${esc(topic_name)}</div>
          ${tagHtml ? `<div class="fp-outcome-tags">${tagHtml}</div>` : ''}
        </div>
        <div class="fp-outcome-pills">
          ${hasBody ? '<span class="fp-outcome-chevron">▶</span>' : ''}
        </div>
      </div>
      ${hasBody ? `<div class="fp-outcome-body"><div class="fp-mt-list">${rows}</div></div>` : ''}
    </div>`;
}

function toggleNblmCard(id) {
  document.getElementById(id).classList.toggle("open");
}

function toggleFpOutcome(headerEl) {
  headerEl.closest(".fp-outcome-card").classList.toggle("open");
}

function toggleFpBloomGroup(headerEl) {
  headerEl.closest(".fp-bloom-group").classList.toggle("open");
}

function toggleFpMinorTopic(headerEl) {
  headerEl.closest(".fp-mt-item").classList.toggle("open");
}


async function copyFocusOverview() {
  if (!_focusOverviewText) return;
  await navigator.clipboard.writeText(_focusOverviewText);
  const btn = document.getElementById("fp-copy-overview-btn");
  const orig = btn.textContent;
  btn.textContent = "Copied!";
  setTimeout(() => { btn.textContent = orig; }, 1800);
}

async function copySubjectPrompt(i) {
  const sp = _focusSubjectPrompts[i];
  if (!sp) return;
  await navigator.clipboard.writeText(sp.prompt);
  const btns = document.querySelectorAll(".fp-subject-card .btn-primary");
  const btn  = btns[i];
  if (!btn) return;
  const orig = btn.textContent;
  btn.textContent = "Copied!";
  setTimeout(() => { btn.textContent = orig; }, 1800);
}
