// ── Import Learning Outcomes from PDF ────────────────────────────────────────

let _extractedOutcomes = [];
let _extractedOutcomeTopicId = null;

async function extractOutcomesFromPDF() {
  const fileEl   = document.getElementById("lo-import-file");
  const topicSel = document.getElementById("lo-import-topic-sel");
  const statusEl = document.getElementById("lo-import-status");

  if (!topicSel.value) { statusEl.textContent = "Select a topic first."; return; }
  if (!fileEl.files.length) { statusEl.textContent = "Choose a PDF file first."; return; }

  statusEl.textContent = "Extracting learning outcomes… (this may take a moment)";
  document.getElementById("lo-import-preview").style.display = "none";

  const formData = new FormData();
  formData.append("file", fileEl.files[0]);
  formData.append("topic_id", topicSel.value);

  const res = await fetch("/api/learning-outcomes/extract-from-pdf", { method: "POST", body: formData });
  if (!res.ok) { statusEl.textContent = `Error: ${await res.text()}`; return; }

  const data = await res.json();
  _extractedOutcomes      = data.outcomes;
  _extractedOutcomeTopicId = parseInt(topicSel.value);

  if (!_extractedOutcomes.length) {
    statusEl.textContent = "No learning outcomes found in this PDF.";
    return;
  }

  statusEl.textContent = `Found ${_extractedOutcomes.length} outcome(s). Select the ones to save.`;

  const listEl = document.getElementById("lo-import-list");
  listEl.innerHTML = _extractedOutcomes.map((o, i) => `
    <label class="heading-check-row">
      <input type="checkbox" class="lo-import-cb" data-idx="${i}" checked />
      <span>${esc(o)}</span>
    </label>
  `).join("");

  document.getElementById("lo-import-preview").style.display = "block";
}

function selectAllExtractedOutcomes(checked) {
  document.querySelectorAll(".lo-import-cb").forEach(cb => { cb.checked = checked; });
}

async function saveExtractedOutcomes() {
  const selected = [...document.querySelectorAll(".lo-import-cb:checked")]
    .map(cb => _extractedOutcomes[parseInt(cb.dataset.idx)]);

  if (!selected.length) {
    document.getElementById("lo-import-status").textContent = "No outcomes selected.";
    return;
  }
  if (!_extractedOutcomeTopicId) {
    document.getElementById("lo-import-status").textContent = "No topic selected.";
    return;
  }

  let saved = 0;
  for (const name of selected) {
    await api("/api/outcomes", {
      method: "POST",
      body: { name, topic_id: _extractedOutcomeTopicId, bloom_level: "recall" },
    });
    saved++;
  }

  document.getElementById("lo-import-preview").style.display = "none";
  document.getElementById("lo-import-status").textContent = `Saved ${saved} learning outcome(s).`;

  // Refresh the outcome list and minor-topic selectors
  await renderOutcomeList(_extractedOutcomeTopicId);
  await _populateOutcomeSelEl(document.getElementById("mt-outcome-sel"));
}


// ── Auto-Designate Minor Topics ───────────────────────────────────────────────

let _autoDesignations = [];
let _autoDesignateAllOutcomes = [];
let _autoDesignateSourcePdf = null;

async function extractAndAutoDesignate() {
  const fileEl   = document.getElementById("ad-pdf-file");
  const statusEl = document.getElementById("ad-status");

  const unitId = _settingsUnitId || _activeUnitId;
  if (!unitId) { statusEl.textContent = "No unit selected. Switch to a unit first."; return; }
  if (!fileEl.files.length) { statusEl.textContent = "Choose a PDF file first."; return; }

  statusEl.textContent = "Extracting headings and matching to outcomes… (this may take a moment)";
  document.getElementById("ad-preview").style.display = "none";

  const formData = new FormData();
  formData.append("file", fileEl.files[0]);
  formData.append("unit_id", unitId);

  const res = await fetch("/api/minor-topics/auto-designate", { method: "POST", body: formData });
  if (!res.ok) { statusEl.textContent = `Error: ${await res.text()}`; return; }

  _adHandleResponse(await res.json(), statusEl);
}

// From-Obsidian variant: headings come from the note's structure (no extraction call)
async function adFromObsidian() {
  const statusEl = document.getElementById("ad-status");
  const unitId = _settingsUnitId || _activeUnitId;
  if (!unitId) { statusEl.textContent = "No unit selected. Switch to a unit first."; return; }
  openObsidianPicker(async (path) => {
    statusEl.textContent = "Reading note and matching headings to outcomes…";
    document.getElementById("ad-preview").style.display = "none";
    try {
      const data = await api("/api/obsidian/auto-designate", { method: "POST",
        body: { path, unit_id: unitId } });
      _adHandleResponse(data, statusEl);
    } catch (e) {
      statusEl.textContent = "Error: " + e.message;
    }
  });
}

function _adHandleResponse(data, statusEl) {
  _autoDesignations       = data.designations;
  _autoDesignateAllOutcomes = data.all_outcomes || [];
  _autoDesignateSourcePdf = data.source_pdf;

  if (!_autoDesignations.length) {
    statusEl.textContent = "No headings found in this document.";
    return;
  }

  const matched   = _autoDesignations.filter(d => d.outcome_id).length;
  const unmatched = _autoDesignations.length - matched;
  statusEl.textContent = `Found ${_autoDesignations.length} heading(s): ${matched} matched, ${unmatched} unmatched. Review and save.`;

  // Build outcome options HTML for dropdowns
  const outcomeOptions = ['<option value="">— skip —</option>',
    ..._autoDesignateAllOutcomes.map(o =>
      `<option value="${o.id}">[${esc(o.topic_name)}] ${esc(o.name)}</option>`)
  ].join("");

  const rows = _autoDesignations.map((d, i) => `
    <tr>
      <td style="padding:6px 8px;vertical-align:middle">
        <label style="display:flex;align-items:center;gap:6px;cursor:pointer">
          <input type="checkbox" class="ad-cb" data-idx="${i}" ${d.outcome_id ? "checked" : ""} />
          <span style="font-size:12px">${esc(d.heading)}</span>
        </label>
      </td>
      <td style="padding:6px 8px;vertical-align:middle">
        <select class="ad-outcome-sel" data-idx="${i}" style="font-size:12px;width:100%;max-width:300px">
          ${outcomeOptions}
        </select>
      </td>
    </tr>
  `).join("");

  document.getElementById("ad-table-wrap").innerHTML = `
    <table style="width:100%;border-collapse:collapse;font-size:12px">
      <thead>
        <tr>
          <th style="text-align:left;padding:4px 8px;border-bottom:1px solid var(--border);font-size:11px;color:var(--muted)">Heading</th>
          <th style="text-align:left;padding:4px 8px;border-bottom:1px solid var(--border);font-size:11px;color:var(--muted)">Learning Outcome</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>`;

  // Pre-select Claude's suggestions in each dropdown
  _autoDesignations.forEach((d, i) => {
    const sel = document.querySelector(`.ad-outcome-sel[data-idx="${i}"]`);
    if (sel && d.outcome_id) sel.value = d.outcome_id;
  });

  // When dropdown changes, auto-check the row checkbox
  document.querySelectorAll(".ad-outcome-sel").forEach(sel => {
    sel.addEventListener("change", () => {
      const cb = document.querySelector(`.ad-cb[data-idx="${sel.dataset.idx}"]`);
      if (cb) cb.checked = !!sel.value;
    });
  });

  document.getElementById("ad-preview").style.display = "block";
}

function selectAllAutoDesignations(checked) {
  document.querySelectorAll(".ad-cb").forEach(cb => { cb.checked = checked; });
}

async function saveAutoDesignations() {
  const statusEl = document.getElementById("ad-status");
  const designations = [];

  document.querySelectorAll(".ad-cb:checked").forEach(cb => {
    const i   = parseInt(cb.dataset.idx);
    const sel = document.querySelector(`.ad-outcome-sel[data-idx="${i}"]`);
    const outcomeId = sel ? parseInt(sel.value) : 0;
    if (!outcomeId) return;
    designations.push({
      heading:    _autoDesignations[i].heading,
      outcome_id: outcomeId,
      source_pdf: _autoDesignateSourcePdf,
    });
  });

  if (!designations.length) {
    statusEl.textContent = "No designations to save (select at least one row with an outcome).";
    return;
  }

  const res = await api("/api/minor-topics/save-designations", {
    method: "POST",
    body: { designations },
  });

  document.getElementById("ad-preview").style.display = "none";
  statusEl.textContent = `Saved ${res.saved} minor topic(s) under their learning outcomes.`;

  // Refresh minor topic outcome selector
  await _populateOutcomeSelEl(document.getElementById("mt-outcome-sel"));
}


async function loadSetupOutcomeTopics() {
  const topicSel   = document.getElementById("outcome-topic-sel");
  const importSel  = document.getElementById("lo-import-topic-sel");
  const prev       = topicSel.value;
  const prevImport = importSel ? importSel.value : "";
  const allTopics  = (await Promise.all(subjects.map(s => api(`/api/subjects/${s.id}/topics`)))).flat();

  const blankHtml = '<option value="">Select topic</option>';
  topicSel.innerHTML = blankHtml;
  if (importSel) importSel.innerHTML = blankHtml;

  allTopics.forEach(t => {
    const sub = subjects.find(s => s.id === t.subject_id);
    const label = sub ? `${sub.name} › ${t.name}` : t.name;

    const o = document.createElement("option");
    o.value = t.id;
    o.textContent = label;
    topicSel.appendChild(o);

    if (importSel) {
      const o2 = document.createElement("option");
      o2.value = t.id;
      o2.textContent = label;
      importSel.appendChild(o2);
    }
  });

  if (prev)       topicSel.value  = prev;
  if (prevImport && importSel) importSel.value = prevImport;
}

// ── Minor Topics Progress ─────────────────────────────────────────────────────

async function loadMinorTopicProgress() {
  let data;
  try {
    const unitParam = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
    data = await api(`/api/dashboard/minor-topics${unitParam}`);
  } catch (e) {
    document.getElementById("mtp-accordion").innerHTML =
      `<div class="empty">Error loading data: ${esc(e.message)}</div>`;
    return;
  }

  const s = data.summary;

  // Stats
  document.getElementById("mtp-total").textContent        = s.total;
  document.getElementById("mtp-covered").textContent      = s.covered;
  document.getElementById("mtp-coverage-pct").textContent = s.total ? s.coverage_pct + "%" : "—";
  // Progress bars
  document.getElementById("mtp-coverage-bar").style.width = s.coverage_pct + "%";
  document.getElementById("mtp-coverage-label").textContent =
    `${s.covered} of ${s.total} tested`;

  // Per-topic accordion
  const acc = document.getElementById("mtp-accordion");
  if (!data.by_topic.length) {
    acc.innerHTML = '<div class="empty">No minor topics found. Add some in Setup.</div>';
    return;
  }

  function quizBarColor(pct) {
    if (pct === null) return "#ccd8e8";
    if (pct >= 75)   return "#007a4c";
    if (pct >= 50)   return "#b06000";
    return "#c42240";
  }

  loadFreeMinorTopics();  // refresh free micro-topics card in parallel
  acc.innerHTML = data.by_topic.map((group, gi) => {
    const total    = group.minor_topics.length;
    const covered  = group.minor_topics.filter(m => m.covered).length;
    const coverPct = total ? Math.round(covered / total * 100) : 0;

    const cards = group.minor_topics.map(mt => {
      let quizRow;
      if (mt.question_count > 0) {
        const pct   = mt.accuracy;
        const color = quizBarColor(pct);
        quizRow = `
          <div class="mtp-metric-row">
            <span class="mtp-metric-label">Quiz</span>
            <div class="mtp-bar-track">
              <div class="mtp-bar-fill" style="width:${pct}%;background:${color}"></div>
            </div>
            <span class="mtp-bar-label" style="color:${color}">${pct}%</span>
            <span class="mtp-bar-detail">${mt.correct_count}/${mt.question_count} correct</span>
          </div>`;
      } else {
        quizRow = `
          <div class="mtp-metric-row">
            <span class="mtp-metric-label">Quiz</span>
            <div class="mtp-bar-track"><div class="mtp-bar-fill" style="width:0%"></div></div>
            <span class="mtp-bar-label mtp-bar-label--none">No data</span>
          </div>`;
      }

      return `
        <div class="mtp-topic-card">
          <div class="mtp-topic-card-header">
            <span class="mtp-topic-card-name">${esc(mt.name)}</span>
            <span class="mtp-topic-card-outcome">${esc(mt.outcome_name)}</span>
          </div>
          ${quizRow}
          <button class="del-btn mtp-del-btn" onclick="deleteMinorTopicFromProgress(this,${mt.id})" title="Delete">✕</button>
        </div>`;
    }).join("");

    return `
      <details class="mtp-group" ${gi === 0 ? "open" : ""}>
        <summary class="mtp-group-summary">
          <span class="mtp-group-name">${esc(group.topic_name)}</span>
          <span class="mtp-group-meta">${esc(group.subject_name)}</span>
          <span class="mtp-group-stats">${covered}/${total} tested</span>
          <div class="mtp-mini-bar"><div class="mtp-mini-fill" style="width:${coverPct}%"></div></div>
        </summary>
        <div class="mtp-topic-list">${cards}</div>
      </details>`;
  }).join("");
}

// ── Free Micro-Topics ─────────────────────────────────────────────────────────

async function loadFreeMinorTopics() {
  if (!_activeUnitId) return;
  const listEl   = document.getElementById("free-mt-list");
  const statusEl = document.getElementById("free-mt-status");
  if (!listEl) return;
  try {
    const items = await api(`/api/free-micro-topics?unit_id=${_activeUnitId}`);
    if (!items.length) {
      listEl.innerHTML = '<div class="text-muted" style="font-size:12px;padding:4px 0">No free micro-topics yet.</div>';
      return;
    }
    listEl.innerHTML = items.map(mt => {
      const acc = mt.accuracy !== null ? `${mt.accuracy}%` : "untested";
      const accCls = mt.accuracy === null ? "text-muted" : mt.accuracy >= 75 ? "" : "fp-badge--critical";
      return `
        <div class="item-row" id="free-mt-${mt.id}" style="display:flex;align-items:center;gap:8px;padding:5px 2px;border-bottom:1px solid var(--border)">
          <span class="item-name" style="flex:1;font-size:13px">${esc(mt.name)}</span>
          <span class="item-meta ${accCls}" style="font-size:11px">${acc}</span>
          <button class="del-btn" onclick="deleteMinorTopicFromProgress(this,${mt.id})" title="Delete">✕</button>
        </div>`;
    }).join("");
  } catch (e) {
    if (statusEl) statusEl.textContent = "Error loading: " + e.message;
  }
}

async function addFreeMicroTopic() {
  const nameEl   = document.getElementById("free-mt-name");
  const statusEl = document.getElementById("free-mt-status");
  const name = nameEl.value.trim();
  if (!name) { statusEl.textContent = "Enter a name."; return; }
  if (!_activeUnitId) { statusEl.textContent = "No unit selected."; return; }
  statusEl.textContent = "Saving…";
  try {
    await api("/api/free-micro-topics", {
      method: "POST",
      body: { name, unit_id: _activeUnitId },
    });
    nameEl.value = "";
    statusEl.textContent = "";
    await loadFreeMinorTopics();
    await loadMinorTopicProgress();  // refresh stats + accordion
  } catch (e) {
    statusEl.textContent = "Error: " + e.message;
  }
}

// ── Inline editing ────────────────────────────────────────────────────────────

function startEditFromBtn(btn) {
  const type        = btn.dataset.type;
  const id          = parseInt(btn.dataset.id);
  const currentName = btn.dataset.name;
  const liId        = `${type === "subject" ? "subj" : type}-li-${id}`;
  const li          = document.getElementById(liId);
  if (!li) return;

  const nameEl    = li.querySelector(".item-name");
  const actionsEl = li.querySelector(".item-actions");

  const input = document.createElement("input");
  input.type      = "text";
  input.value     = currentName;
  input.className = "inline-edit-input";

  const confirmBtn = document.createElement("button");
  confirmBtn.textContent = "✓";
  confirmBtn.className   = "edit-btn edit-btn--confirm";
  confirmBtn.title       = "Save";

  const cancelBtn = document.createElement("button");
  cancelBtn.textContent = "✕";
  cancelBtn.className   = "del-btn";
  cancelBtn.title       = "Cancel";

  const urlMap = { subject: "subjects", topic: "topics", outcome: "outcomes" };

  const save = async () => {
    const newName = input.value.trim();
    if (!newName || newName === currentName) { cancelEdit(); return; }
    await api(`/api/${urlMap[type]}/${id}`, {
      method: "PATCH",
      body: { name: newName, topic_id: 0, subject_id: 0, bloom_level: "recall" },
    });
    if (type === "subject") {
      await fetchSubjects();
      renderSubjectList();
      populateSubjectSelect(document.getElementById("topic-subject-sel"), false);
    } else if (type === "topic") {
      await renderTopicList(document.getElementById("topic-subject-sel").value);
    } else {
      await renderOutcomeList(document.getElementById("outcome-topic-sel").value);
    }
  };

  const cancelEdit = () => {
    nameEl.style.display    = "";
    actionsEl.style.display = "";
    input.remove();
    confirmBtn.remove();
    cancelBtn.remove();
  };

  nameEl.style.display    = "none";
  actionsEl.style.display = "none";

  input.addEventListener("keydown", e => {
    if (e.key === "Enter")  save();
    if (e.key === "Escape") cancelEdit();
  });
  confirmBtn.addEventListener("click", save);
  cancelBtn.addEventListener("click", cancelEdit);

  li.appendChild(input);
  li.appendChild(confirmBtn);
  li.appendChild(cancelBtn);
  input.focus();
  input.select();
}

async function backfillMinorTopics() {
  const btn = document.querySelector('[onclick="backfillMinorTopics()"]');
  const status = document.getElementById("backfill-status");
  btn.disabled = true;
  status.textContent = "Running — this may take a minute…";
  try {
    const unitParam = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
    const result = await api(`/api/minor-topics/backfill${unitParam}`, { method: "POST" });
    status.textContent = result.message;
    await loadMinorTopicProgress();
  } catch (e) {
    status.textContent = "Error: " + e.message;
  } finally {
    btn.disabled = false;
  }
}
