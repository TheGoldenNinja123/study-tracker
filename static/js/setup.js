// ── Sessions ──────────────────────────────────────────────────────────────────

async function loadSessions() {
  const container = document.getElementById("session-list");
  container.innerHTML = '<div class="empty"><strong>Loading...</strong></div>';

  const unitParam = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
  const sessions = await api(`/api/sessions${unitParam}`);

  if (!sessions.length) {
    container.innerHTML = '<div class="empty"><strong>No sessions yet.</strong>Import a quiz using import_quiz.py to get started.</div>';
    return;
  }

  container.innerHTML = sessions.map(s => {
    const acc = s.question_count
      ? Math.round(s.correct_count / s.question_count * 100)
      : null;
    const date = s.created_at.split("T")[0] || s.created_at.slice(0, 10);
    return `
      <div class="session-item">
        <div>
          <div style="font-weight:600">${esc(s.name)}</div>
          <div class="text-muted">${esc(s.subject_name || "—")} › ${esc(s.topic_name || "—")} · ${date}</div>
        </div>
        <span class="badge ${(s.source_type === "notebooklm" || s.source_type === "notebook") ? "recall" : "application"}">${s.source_type}</span>
        <span class="acc-pill">${acc !== null ? acc + "%" : "—"}</span>
        <div class="text-muted">${s.question_count} questions</div>
        <button class="del-btn" onclick="deleteSession(${s.id})" title="Delete session">✕</button>
      </div>
    `;
  }).join("");
}

async function deleteSession(id) {
  if (!confirm("Delete this session and all its questions?")) return;
  await api(`/api/sessions/${id}`, { method: "DELETE" });
  await loadSessions();
}

// ── Setup ─────────────────────────────────────────────────────────────────────

async function loadSetup() {
  // Silently remove any duplicate minor topics created before the single-save fix
  api("/api/minor-topics/dedup", { method: "POST" }).catch(() => {});
  // Fetch subjects for the unit currently selected in settings (or all if none)
  await fetchSubjects({ allUnits: !_settingsUnitId, unitId: _settingsUnitId });
  renderSubjectList();

  // Populate the "add subject" unit selector, defaulting to the settings unit
  const newSubjectUnit = document.getElementById("new-subject-unit");
  if (newSubjectUnit) {
    newSubjectUnit.innerHTML = _units.map(u =>
      `<option value="${u.id}"${u.id === _settingsUnitId ? " selected" : ""}>${esc(u.name)}</option>`
    ).join("");
  }

  populateSubjectSelect(document.getElementById("topic-subject-sel"), false);
  document.getElementById("topic-subject-sel").onchange = onSetupSubjectChange;
  await renderTopicList("");  // show all topics on load

  const topicSel   = document.getElementById("outcome-topic-sel");
  const importSel  = document.getElementById("lo-import-topic-sel");

  // Populate all topics across all subjects for outcome + import dropdowns
  const allTopics = (await Promise.all(subjects.map(s => api(`/api/subjects/${s.id}/topics`)))).flat();
  const blankHtml = '<option value="">Select topic</option>';
  topicSel.innerHTML = blankHtml;
  if (importSel) importSel.innerHTML = blankHtml;

  allTopics.forEach(t => {
    const sub   = subjects.find(s => s.id === t.subject_id);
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
  topicSel.onchange = () => renderOutcomeList(topicSel.value);
  await renderOutcomeList("");  // show all outcomes on load

  // Populate minor topics outcome selector
  await populateMinorTopicOutcomeSel();

  // Show filename on file input change
  document.getElementById("mt-pdf-file").addEventListener("change", e => {
    const name = e.target.files[0]?.name ?? "No file chosen";
    document.getElementById("mt-file-name").textContent = name;
  });
}

async function onSetupSubjectChange() {
  const subjectId = document.getElementById("topic-subject-sel").value;
  await renderTopicList(subjectId);
}

function renderSubjectList() {
  const ul = document.getElementById("subject-list");
  if (!subjects.length) {
    ul.innerHTML = '<li style="color:var(--text-muted);font-size:12px;padding:8px">No subjects yet.</li>';
    return;
  }
  ul.innerHTML = subjects.map(s => {
    const unit = _units.find(u => u.id === s.unit_id);
    const unitBadge = unit ? `<span class="item-meta"> · ${esc(unit.name)}</span>` : "";
    return `
    <li id="subj-li-${s.id}">
      <div><span class="item-name">${esc(s.name)}</span>${unitBadge}</div>
      <div class="item-actions">
        <button class="edit-btn" data-type="subject" data-id="${s.id}" data-name="${esc(s.name)}" onclick="startEditFromBtn(this)" title="Rename">✎</button>
        <button class="del-btn" onclick="deleteSubject(this,${s.id})" title="Delete">✕</button>
      </div>
    </li>`;
  }).join("");
}

async function renderTopicList(subjectId) {
  const ul = document.getElementById("topic-list");
  const topics = subjectId
    ? await api(`/api/subjects/${subjectId}/topics`)
    : (await Promise.all(subjects.map(s => api(`/api/subjects/${s.id}/topics`)))).flat();
  if (!topics.length) {
    ul.innerHTML = '<li style="color:var(--text-muted);font-size:12px;padding:8px">No topics yet.</li>';
    return;
  }
  ul.innerHTML = topics.map(t => {
    const sub = subjects.find(s => s.id === t.subject_id);
    const meta = !subjectId && sub ? `<span class="item-meta"> · ${esc(sub.name)}</span>` : "";
    return `
      <li id="topic-li-${t.id}">
        <div><span class="item-name">${esc(t.name)}</span>${meta}</div>
        <div class="item-actions">
          <button class="edit-btn" data-type="topic" data-id="${t.id}" data-name="${esc(t.name)}" onclick="startEditFromBtn(this)" title="Rename">✎</button>
          <button class="del-btn" onclick="deleteTopic(this,${t.id})" title="Delete">✕</button>
        </div>
      </li>`;
  }).join("");
}

async function renderOutcomeList(topicId) {
  const ul = document.getElementById("outcome-list");
  let outcomes;
  if (topicId) {
    outcomes = await api(`/api/topics/${topicId}/outcomes`);
  } else {
    const allTopics = (await Promise.all(subjects.map(s => api(`/api/subjects/${s.id}/topics`)))).flat();
    outcomes = (await Promise.all(allTopics.map(t =>
      api(`/api/topics/${t.id}/outcomes`).then(os => os.map(o => ({ ...o, _topic_name: t.name })))
    ))).flat();
  }
  if (!outcomes.length) {
    ul.innerHTML = '<li style="color:var(--text-muted);font-size:12px;padding:8px">No outcomes yet.</li>';
    return;
  }
  // Group by name+topic so the 3 auto-created bloom records appear as one row
  const groups = [];
  const groupMap = {};
  for (const o of outcomes) {
    const key = `${o.topic_id}:${o.name}`;
    if (!groupMap[key]) {
      groupMap[key] = { name: o.name, topic_id: o.topic_id, _topic_name: o._topic_name, blooms: [] };
      groups.push(groupMap[key]);
    }
    groupMap[key].blooms.push(o);
  }

  ul.innerHTML = groups.map(g => {
    const topicMeta = !topicId && g._topic_name
      ? `<span class="item-meta"> · ${esc(g._topic_name)}</span>` : "";
    const bloomBadges = g.blooms.map(o =>
      `<span class="badge ${o.bloom_level}" style="font-size:9px;padding:1px 6px">${cap(o.bloom_level)}</span>`
    ).join("");
    const allIds = `[${g.blooms.map(o => o.id).join(",")}]`;
    const firstId = g.blooms[0].id;
    return `
      <li id="outcome-li-${firstId}">
        <div style="display:flex;flex-direction:column;gap:4px">
          <div>
            <span class="item-name">${esc(g.name)}</span>
            ${topicMeta}
          </div>
          <div style="display:flex;gap:4px">${bloomBadges}</div>
        </div>
        <div class="item-actions">
          <button class="del-btn" onclick="deleteOutcomeGroup(this,${allIds},${g.blooms[0].topic_id})" title="Delete">✕</button>
        </div>
      </li>`;
  }).join("");
}

async function addSubject() {
  const input   = document.getElementById("new-subject");
  const unitSel = document.getElementById("new-subject-unit");
  const name    = input.value.trim();
  if (!name) return;
  const unit_id = unitSel ? (parseInt(unitSel.value) || null) : (_activeUnitId || null);
  await api("/api/subjects", { method: "POST", body: { name, unit_id } });
  input.value = "";
  await fetchSubjects({ unitId: _settingsUnitId });
  renderSubjectList();
  populateSubjectSelect(document.getElementById("topic-subject-sel"), false);
}

async function addTopic() {
  const subjectId = document.getElementById("topic-subject-sel").value;
  const input     = document.getElementById("new-topic");
  const name      = input.value.trim();
  if (!name || !subjectId) return alert("Select a subject first.");
  await api("/api/topics", { method: "POST", body: { name, subject_id: parseInt(subjectId) } });
  input.value = "";
  await renderTopicList(subjectId);
  // Refresh outcome topic dropdown
  await loadSetupOutcomeTopics();
}

async function addOutcome() {
  const topicId = document.getElementById("outcome-topic-sel").value;
  const input   = document.getElementById("new-outcome");
  const name    = input.value.trim();
  if (!name || !topicId) return alert("Select a topic first.");
  await Promise.all(["recall", "application", "integration"].map(bloom =>
    api("/api/outcomes", { method: "POST", body: { name, topic_id: parseInt(topicId), bloom_level: bloom } })
  ));
  input.value = "";
  await renderOutcomeList(topicId);
}

// ── Inline delete confirmation (avoids window.confirm) ────────────────────────
let _pendingDelBtn = null;
let _pendingDelTimer = null;

function armDelete(btn, callback) {
  if (_pendingDelBtn === btn) {
    clearTimeout(_pendingDelTimer);
    _pendingDelBtn = null;
    btn.textContent = "✕";
    btn.classList.remove("del-btn-armed");
    callback();
    return;
  }
  if (_pendingDelBtn) {
    _pendingDelBtn.textContent = "✕";
    _pendingDelBtn.classList.remove("del-btn-armed");
    clearTimeout(_pendingDelTimer);
  }
  _pendingDelBtn = btn;
  btn.textContent = "Sure?";
  btn.classList.add("del-btn-armed");
  _pendingDelTimer = setTimeout(() => {
    if (_pendingDelBtn === btn) {
      btn.textContent = "✕";
      btn.classList.remove("del-btn-armed");
      _pendingDelBtn = null;
    }
  }, 3000);
}

async function deleteSubject(btn, id) {
  armDelete(btn, async () => {
    await api(`/api/subjects/${id}`, { method: "DELETE" });
    await fetchSubjects({ unitId: _settingsUnitId });
    renderSubjectList();
    populateSubjectSelect(document.getElementById("topic-subject-sel"), false);
    await renderTopicList("");
    await renderOutcomeList("");
  });
}

async function deleteTopic(btn, id) {
  armDelete(btn, async () => {
    await api(`/api/topics/${id}`, { method: "DELETE" });
    const subjectId = document.getElementById("topic-subject-sel").value;
    await renderTopicList(subjectId);
    await renderOutcomeList(document.getElementById("outcome-topic-sel").value);
  });
}

async function deleteOutcome(id, topicId) {
  await api(`/api/outcomes/${id}`, { method: "DELETE" });
  await renderOutcomeList(topicId || document.getElementById("outcome-topic-sel").value);
}

async function deleteOutcomeGroup(btn, ids, topicId) {
  armDelete(btn, async () => {
    await Promise.all(ids.map(id => api(`/api/outcomes/${id}`, { method: "DELETE" })));
    await renderOutcomeList(topicId || document.getElementById("outcome-topic-sel").value);
    await loadSetupOutcomeTopics();
    await _populateOutcomeSelEl(document.getElementById("mt-outcome-sel"));
  });
}

// ── Minor Topics ──────────────────────────────────────────────────────────────

let _extractedHeadings = [];
let _extractedOutcomeIds = []; // all bloom variant IDs for the selected logical outcome
let _extractedOutcomeId  = null; // primary ID (kept for loadMinorTopics compat)
let _extractedFilename   = null;

async function _populateOutcomeSelEl(sel) {
  if (!sel) return;
  const outcomes = await api("/api/outcomes");
  // Group all bloom variants by name+topic, collect all their IDs
  const groupMap = {};
  const groupOrder = [];
  for (const o of outcomes) {
    const key = `${o.topic_id}:${o.name}`;
    if (!groupMap[key]) {
      groupMap[key] = { label: `${o.subject_name} › ${o.topic_name} › ${o.name}`, ids: [] };
      groupOrder.push(key);
    }
    groupMap[key].ids.push(o.id);
  }
  sel.innerHTML = '<option value="">Select learning outcome</option>';
  for (const key of groupOrder) {
    const g = groupMap[key];
    const opt = document.createElement("option");
    opt.value = g.ids[0];
    opt.dataset.allIds = g.ids.join(",");
    opt.textContent = g.label;
    sel.appendChild(opt);
  }
}

async function populateMinorTopicOutcomeSel() {
  await _populateOutcomeSelEl(document.getElementById("mt-outcome-sel"));
}

async function extractMinorTopics() {
  const sel      = document.getElementById("mt-outcome-sel");
  const fileEl   = document.getElementById("mt-pdf-file");
  const statusEl = document.getElementById("mt-extract-status");

  if (!sel.value) { statusEl.textContent = "Select a learning outcome first."; return; }
  if (!fileEl.files.length) { statusEl.textContent = "Choose a PDF file first."; return; }

  statusEl.textContent = "Extracting headings… (this may take a moment)";
  document.getElementById("mt-heading-preview").style.display = "none";

  const formData = new FormData();
  formData.append("file", fileEl.files[0]);
  formData.append("outcome_id", sel.value);

  const res = await fetch("/api/minor-topics/extract", { method: "POST", body: formData });
  if (!res.ok) {
    statusEl.textContent = `Error: ${await res.text()}`;
    return;
  }

  const data = await res.json();
  _extractedHeadings  = data.headings;
  _extractedOutcomeId = parseInt(sel.value);
  _extractedOutcomeIds = (sel.selectedOptions[0]?.dataset.allIds || sel.value)
    .split(",").map(Number).filter(Boolean);
  _extractedFilename  = fileEl.files[0]?.name ?? null;

  statusEl.textContent = `Found ${_extractedHeadings.length} heading(s). Select the ones to save.`;

  const listEl = document.getElementById("mt-heading-list");
  listEl.innerHTML = _extractedHeadings.map((h, i) => `
    <label class="heading-check-row">
      <input type="checkbox" class="mt-heading-cb" data-idx="${i}" checked />
      <span>${esc(h)}</span>
    </label>
  `).join("");

  document.getElementById("mt-heading-preview").style.display = "block";
}

function selectAllHeadings(checked) {
  document.querySelectorAll(".mt-heading-cb").forEach(cb => { cb.checked = checked; });
}

async function saveMinorTopics() {
  const selected = [...document.querySelectorAll(".mt-heading-cb:checked")]
    .map(cb => _extractedHeadings[parseInt(cb.dataset.idx)]);

  if (!selected.length) {
    document.getElementById("mt-extract-status").textContent = "No headings selected.";
    return;
  }

  // Save to primary outcome ID only — backend sibling expansion shows them under all bloom levels
  await api("/api/minor-topics", {
    method: "POST",
    body: { outcome_id: _extractedOutcomeId, names: selected, source_pdf: _extractedFilename },
  });

  document.getElementById("mt-heading-preview").style.display = "none";
  document.getElementById("mt-extract-status").textContent =
    `Saved ${selected.length} minor topic(s).`;
  await loadMinorTopics(_extractedOutcomeId);
}

async function loadMinorTopics(outcomeId) {
  const container = document.getElementById("mt-existing-list");
  if (!outcomeId) { container.innerHTML = ""; return; }

  const items = await api(`/api/outcomes/${outcomeId}/minor-topics`);
  if (!items.length) {
    container.innerHTML = '<div class="text-muted" style="padding:8px 0">No minor topics for this outcome yet.</div>';
    return;
  }

  container.innerHTML = `
    <div class="minor-topic-existing-label">Saved minor topics:</div>
    <ul class="setup-list">
      ${items.map(mt => `
        <li>
          <div>
            <span>${esc(mt.name)}</span>
            ${mt.source_pdf ? `<span class="item-meta"> · ${esc(mt.source_pdf)}</span>` : ""}
          </div>
          <div style="display:flex;align-items:center;gap:8px">
            <span class="mt-coverage-badge ${mt.covered ? 'covered' : 'not-tested'}">
              ${mt.covered ? `${mt.question_count}q` : "not tested"}
            </span>
            <button class="del-btn" onclick="deleteMinorTopic(this,${mt.id},${outcomeId})" title="Delete">✕</button>
          </div>
        </li>
      `).join("")}
    </ul>`;
}

async function deleteMinorTopic(btn, id, outcomeId) {
  armDelete(btn, async () => {
    await api(`/api/minor-topics/${id}`, { method: "DELETE" });
    await loadMinorTopics(outcomeId);
    await loadMinorTopicProgress();
  });
}

async function deleteMinorTopicFromProgress(btn, id) {
  armDelete(btn, async () => {
    await api(`/api/minor-topics/${id}`, { method: "DELETE" });
    await loadMinorTopicProgress();
  });
}
