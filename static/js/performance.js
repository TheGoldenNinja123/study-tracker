// ── Bloom's Breakdown ─────────────────────────────────────────────────────────

async function loadBloom() {
  await fetchSubjects();
  populateSubjectSelect(document.getElementById("perf-subject"), true);

  const subjectSel = document.getElementById("perf-subject");
  const topicSel   = document.getElementById("perf-topic");

  subjectSel.onchange = async () => {
    await populateTopicSelect(topicSel, subjectSel.value, true);
    renderBloom();
    renderWeakestTopics();
    renderUntestedTopics();
  };
  topicSel.onchange = () => {
    renderBloom();
    renderWeakestTopics();
    renderUntestedTopics();
  };

  await renderBloom();
}

async function renderBloom() {
  const subjectId = document.getElementById("perf-subject").value || null;
  const topicId   = document.getElementById("perf-topic").value   || null;

  const params = new URLSearchParams();
  if (subjectId)       params.set("subject_id", subjectId);
  if (topicId)         params.set("topic_id",   topicId);
  if (!subjectId && !topicId && _activeUnitId) params.set("unit_id", _activeUnitId);

  const data = await api(`/api/dashboard/bloom?${params}`);

  const levels = ["recall", "application", "integration"];
  const ids    = { recall: "recall", application: "app", integration: "analysis" };

  levels.forEach(lvl => {
    const d = data[lvl];
    const id = ids[lvl];
    if (d) {
      document.getElementById(`bloom-${id}-pct`).textContent    = `${d.accuracy}%`;
      document.getElementById(`bloom-${id}-detail`).textContent = `${d.correct} / ${d.total} correct`;
      renderBloomRing(`bloom-${id}-ring`, d.accuracy);
    } else {
      document.getElementById(`bloom-${id}-pct`).textContent    = "—";
      document.getElementById(`bloom-${id}-detail`).textContent = "no data";
      renderBloomRing(`bloom-${id}-ring`, null);
    }
  });

  const labels  = ["Recall", "Application", "Integration"];
  const correct = levels.map(l => data[l]?.correct   ?? 0);
  const wrong   = levels.map(l => data[l]?.incorrect ?? 0);

  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const tickColor  = isDark ? "#8c8078" : "#8a7e76";
  const gridColor  = isDark ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.06)";
  const greenColor = isDark ? "#4ade80" : "#2d7a4a";
  const redColor   = isDark ? "#f87171" : "#c23b3b";

  if (bloomChart) bloomChart.destroy();
  bloomChart = new Chart(document.getElementById("bloom-chart"), {
    type: "bar",
    data: {
      labels,
      datasets: [
        { label: "Correct",   data: correct, backgroundColor: greenColor, borderColor: greenColor, borderWidth: 1 },
        { label: "Incorrect", data: wrong,   backgroundColor: redColor,   borderColor: redColor,   borderWidth: 1 },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          position: "top",
          labels: { color: tickColor, font: { family: "'JetBrains Mono', 'SFMono-Regular', Consolas, 'Courier New', monospace" } },
        },
      },
      scales: {
        x: {
          grid: { color: gridColor, display: true },
          ticks: { color: tickColor, font: { family: "'JetBrains Mono', 'SFMono-Regular', Consolas, 'Courier New', monospace" } },
        },
        y: {
          beginAtZero: true,
          ticks: { stepSize: 1, color: tickColor, font: { family: "'JetBrains Mono', 'SFMono-Regular', Consolas, 'Courier New', monospace" } },
          grid: { color: gridColor },
        },
      },
    },
  });
}

// ── Due for Review ────────────────────────────────────────────────────────────

async function loadReview() {
  const container = document.getElementById("review-list");
  container.innerHTML = '<div class="empty"><strong>Loading...</strong></div>';

  const unitParam = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
  const items = await api(`/api/dashboard/due-for-review${unitParam}`);

  if (!items.length) {
    container.innerHTML = '<div class="empty"><strong>All caught up!</strong>No outcomes are due for review right now.</div>';
    await loadNotebookWeakTopics();
    return;
  }

  container.innerHTML = items.map(item => `
    <div class="review-item">
      <div>
        <div class="outcome-name">${esc(item.name)}</div>
        <div class="outcome-meta">${esc(item.subject_name)} › ${esc(item.topic_name)}</div>
      </div>
      <span class="badge ${item.bloom_level}">${cap(item.bloom_level)}</span>
      <span class="acc-pill">${item.accuracy}%</span>
      <div>
        <span class="badge ${item.urgency}">${cap(item.urgency)}</span>
        <div class="days-ago">${item.days_since}d ago</div>
      </div>
    </div>
  `).join("");

  // Also populate the notebook weak topics list alongside the review queue
  await loadNotebookWeakTopics();
}

// ── Outcome Mapping ───────────────────────────────────────────────────────────

async function loadMapping() {
  const subjectSel = document.getElementById("perf-subject");
  const topicSel   = document.getElementById("perf-topic");
  subjectSel.onchange = async () => {
    await populateTopicSelect(topicSel, subjectSel.value, true);
    renderBloom();
    renderMapping();
  };
  topicSel.onchange = () => { renderBloom(); renderMapping(); };
  await renderMapping();
}

async function renderMapping() {
  const container = document.getElementById("mapping-list");
  container.innerHTML = '<div class="empty"><strong>Loading...</strong></div>';

  const subjectId = document.getElementById("perf-subject").value || null;
  const topicId   = document.getElementById("perf-topic").value   || null;

  const params = new URLSearchParams();
  if (subjectId)       params.set("subject_id", subjectId);
  if (topicId)         params.set("topic_id",   topicId);
  if (!subjectId && !topicId && _activeUnitId) params.set("unit_id", _activeUnitId);

  const outcomes = await api(`/api/dashboard/outcome-mapping?${params}`);

  if (!outcomes.length) {
    container.innerHTML = '<div class="empty"><strong>No outcomes found.</strong> Add learning outcomes in Setup first.</div>';
    return;
  }

  // Group: subject → outcome key → bloom variant
  const subjectOrder = [];
  const subjectMap   = {};  // subject_name → { outcomeOrder, outcomeMap }

  for (const o of outcomes) {
    if (!subjectMap[o.subject_name]) {
      subjectMap[o.subject_name] = { outcomeOrder: [], outcomeMap: {} };
      subjectOrder.push(o.subject_name);
    }
    const sm  = subjectMap[o.subject_name];
    const key = `${o.topic_name}::${o.outcome_name}`;
    if (!sm.outcomeMap[key]) {
      sm.outcomeMap[key] = { name: o.outcome_name, topic: o.topic_name, blooms: {} };
      sm.outcomeOrder.push(key);
    }
    sm.outcomeMap[key].blooms[o.bloom_level] = o;
  }

  let oid = 0;  // global counter for unique DOM IDs
  container.innerHTML = subjectOrder.map((subj, si) => {
    const sm = subjectMap[subj];

    const outcomesHtml = sm.outcomeOrder.map(key => {
      const og       = sm.outcomeMap[key];
      const bloomOrder = ["recall", "application", "integration"];

      const bloomRows = bloomOrder.map(bl => {
        const o = og.blooms[bl];
        if (!o) return "";
        const acc      = o.question_count > 0 ? o.accuracy : null;
        const barClass = acc === null ? "" : acc >= 75 ? "" : acc >= 50 ? "mid" : "low";
        const nbNote   = (o.notebook_count > 0 && o.question_count > 0)
          ? ` · ${o.notebook_count} via notebook` : "";
        const statText = acc !== null ? `${acc}% (${o.question_count}q${nbNote})` : "no data";
        const bid      = `bq-${oid}`;
        oid++;

        const questions = (o.questions || []).map(q => `
          <div class="q-row">
            <span class="q-icon">${q.correct ? "✅" : "❌"}</span>
            <span class="q-text">${renderChem(q.text)}</span>
          </div>`).join("");

        return `
          <div class="map-bloom-row" onclick="toggleMapBloom('${bid}', this)">
            <span class="badge ${bl} map-bloom-badge">${cap(bl)}</span>
            <div class="accuracy-bar-wrap map-bloom-bar">
              <div class="accuracy-bar ${barClass}" style="width:${acc ?? 0}%"></div>
            </div>
            <span class="map-bloom-stat text-muted">${statText}</span>
            <span class="map-bloom-chevron">▶</span>
          </div>
          <div class="map-bloom-questions" id="${bid}">
            ${questions || '<div class="map-no-q">No questions mapped yet.</div>'}
          </div>`;
      }).filter(Boolean).join("");

      const outId = `mo-${si}-${sm.outcomeOrder.indexOf(key)}`;
      return `
        <div class="map-outcome">
          <div class="map-outcome-header" onclick="toggleMapOutcome('${outId}', this)">
            <div class="map-outcome-name">${esc(og.name)}</div>
            <div class="map-outcome-topic text-muted">${esc(og.topic)}</div>
            <span class="map-outcome-chevron">▶</span>
          </div>
          <div class="map-outcome-body" id="${outId}">
            ${bloomRows}
          </div>
        </div>`;
    }).join("");

    return `
      <div class="map-subject">
        <div class="map-subject-header" onclick="toggleMapSubject('ms-${si}', this)">
          <span class="map-subject-name">${esc(subj)}</span>
          <span class="map-subject-chevron">▶</span>
        </div>
        <div class="map-subject-body" id="ms-${si}">
          ${outcomesHtml}
        </div>
      </div>`;
  }).join("");
}

function toggleMapSubject(id, header) {
  document.getElementById(id).classList.toggle("open");
  header.classList.toggle("open");
}

function toggleMapOutcome(id, header) {
  document.getElementById(id).classList.toggle("open");
  header.classList.toggle("open");
}

function toggleMapBloom(id, row) {
  document.getElementById(id).classList.toggle("open");
  row.classList.toggle("open");
}

// ── Notebook Quiz Sessions (Performance page) ─────────────────────────────────

async function renderNotebookSessions() {
  const container = document.getElementById("nb-session-list");
  if (!container) return;
  container.innerHTML = '<div class="empty"><strong>Loading...</strong></div>';

  const unitParam = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
  const sessions  = await api(`/api/dashboard/notebook-sessions${unitParam}`);

  if (!sessions.length) {
    container.innerHTML = '<div class="empty"><strong>No notebook quiz sessions yet.</strong>Take a quiz from a notebook to see results here.</div>';
    return;
  }

  let sid = 0;
  container.innerHTML = sessions.map(sess => {
    const acc      = sess.accuracy;
    const accText  = acc !== null ? `${acc}%` : "—";
    const barClass = acc === null ? "" : acc >= 75 ? "" : acc >= 50 ? "mid" : "low";
    const date     = (sess.created_at || "").split("T")[0] || sess.created_at;
    const bqid     = `nbs-${sid++}`;

    const qHtml = (sess.questions || []).map(q => `
      <div class="q-row">
        <span class="q-icon">${q.correct ? "✅" : "❌"}</span>
        <div class="q-right">
          <span class="q-text">${renderChem(q.text)}</span>
          ${q.minor_topic_name ? `<span class="q-tag">${esc(q.minor_topic_name)}</span>` : ""}
        </div>
      </div>`).join("") || '<div class="map-no-q">No questions recorded.</div>';

    return `
      <div class="map-outcome">
        <div class="map-outcome-header" onclick="toggleMapOutcome('${bqid}', this)">
          <div>
            <div class="map-outcome-name">${esc(sess.session_name)}</div>
            <div class="map-outcome-topic text-muted">${esc(sess.notebook_name)} &middot; ${date}</div>
          </div>
          <div style="display:flex;align-items:center;gap:10px;margin-left:auto">
            <div class="accuracy-bar-wrap map-bloom-bar" style="width:80px">
              <div class="accuracy-bar ${barClass}" style="width:${acc ?? 0}%"></div>
            </div>
            <span class="map-bloom-stat text-muted">${accText} (${sess.total}q)</span>
          </div>
          <span class="map-outcome-chevron">▶</span>
        </div>
        <div class="map-outcome-body" id="${bqid}">
          ${qHtml}
        </div>
      </div>`;
  }).join("");
}

// ── Notebook Quiz Weak Topics (Review page) ───────────────────────────────────

async function loadNotebookWeakTopics() {
  const container = document.getElementById("nb-weak-list");
  if (!container) return;
  container.innerHTML = '<div class="empty"><strong>Loading...</strong></div>';

  const unitParam = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
  const sessions  = await api(`/api/dashboard/notebook-sessions${unitParam}`);

  // Aggregate accuracy per minor topic across all notebook sessions
  const topicMap = {};  // name → { correct, total }
  for (const sess of sessions) {
    for (const q of (sess.questions || [])) {
      if (!q.minor_topic_name) continue;
      if (!topicMap[q.minor_topic_name]) topicMap[q.minor_topic_name] = { correct: 0, total: 0 };
      topicMap[q.minor_topic_name].total++;
      if (q.correct) topicMap[q.minor_topic_name].correct++;
    }
  }

  const weak = Object.entries(topicMap)
    .map(([name, s]) => ({ name, correct: s.correct, total: s.total, accuracy: Math.round(s.correct / s.total * 100) }))
    .filter(t => t.accuracy < 70 && t.total >= 2)
    .sort((a, b) => a.accuracy - b.accuracy);

  if (!weak.length) {
    container.innerHTML = '<div class="empty"><strong>No weak notebook topics found.</strong>Either you\'re doing great, or there aren\'t enough attempts yet (need ≥2 per topic).</div>';
    return;
  }

  container.innerHTML = weak.map(t => `
    <div class="review-item">
      <div>
        <div class="outcome-name">${esc(t.name)}</div>
        <div class="outcome-meta">Notebook quiz topic</div>
      </div>
      <span class="acc-pill">${t.accuracy}%</span>
      <div class="days-ago">${t.correct}/${t.total} correct</div>
    </div>`).join("");
}
