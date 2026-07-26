// ── Settings page ─────────────────────────────────────────────────────────────

let _currentSettingsTab = "setup";

function switchSettingsTab(tab) {
  _currentSettingsTab = tab;
  ["setup", "sessions", "minor-topics", "past-papers"].forEach(t => {
    document.getElementById(`settings-pane-${t}`).style.display = t === tab ? "" : "none";
    document.getElementById(`stab-${t}`).classList.toggle("active", t === tab);
  });
  if (tab === "sessions")     loadSessions();
  if (tab === "minor-topics") loadMinorTopicProgress();
  if (tab === "past-papers")  loadPastPapers();
}

async function loadSettings() {
  await loadSetup();
}

// ── Unit Management (Settings) ────────────────────────────────────────────────

async function loadUnitsSettings() {
  const units = await api("/api/units");
  _units = units;  // keep in sync
  const ul = document.getElementById("units-list");
  if (!units.length) {
    ul.innerHTML = '<li style="color:var(--text-muted);font-size:12px;padding:8px">No units yet.</li>';
    return;
  }
  ul.innerHTML = units.map(u => `
    <li id="unit-li-${u.id}">
      <div>
        <span class="item-name">${esc(u.name)}</span>
        ${u.planner_key ? `<span class="item-meta"> · ${esc(u.planner_key)}</span>` : ""}
        ${u.exam_date ? `<span class="item-meta"> · exam ${esc(u.exam_date)}</span>` : ""}
        ${u.id === _activeUnitId ? ' <span class="planner-badge" style="background:var(--primary-dark);color:#fff;font-size:10px;padding:1px 6px;border-radius:4px">Active</span>' : ""}
      </div>
      <div class="item-actions">
        <button class="edit-btn" onclick="openUnitEditModal(${u.id},'${esc(u.name)}','${esc(u.planner_key||'')}','${esc(u.exam_date||'')}')" title="Edit">✎</button>
        <button class="del-btn" onclick="deleteUnit(this,${u.id})" title="Delete">✕</button>
      </div>
    </li>
  `).join("");
}

async function addUnit() {
  const name = document.getElementById("new-unit-name").value.trim();
  const key  = document.getElementById("new-unit-key").value.trim();
  const exam = document.getElementById("new-unit-exam-date").value;
  const status = document.getElementById("unit-add-status");
  if (!name) { status.textContent = "Name is required."; return; }
  status.textContent = "Saving…";
  try {
    const u = await api("/api/units", { method: "POST",
      body: { name, planner_key: key || null, exam_date: exam || null } });
    _units.push(u);
    document.getElementById("new-unit-name").value = "";
    document.getElementById("new-unit-key").value  = "";
    document.getElementById("new-unit-exam-date").value = "";
    status.textContent = "Unit added.";
    await loadUnitsSettings();
    await loadUnitSwitcher();
  } catch(e) {
    status.textContent = "Error: " + e.message;
  }
}

function openUnitEditModal(id, name, key, examDate) {
  document.getElementById("unit-edit-id").value   = id;
  document.getElementById("unit-edit-name").value = name;
  document.getElementById("unit-edit-key").value  = key;
  document.getElementById("unit-edit-exam-date").value = examDate || "";
  document.getElementById("unit-edit-status").textContent = "";
  document.getElementById("unit-edit-backdrop").style.display = "";
  setTimeout(() => document.getElementById("unit-edit-name").focus(), 50);
}

function closeUnitEditModal() {
  document.getElementById("unit-edit-backdrop").style.display = "none";
}

async function saveUnitEdit() {
  const id   = parseInt(document.getElementById("unit-edit-id").value);
  const name = document.getElementById("unit-edit-name").value.trim();
  const key  = document.getElementById("unit-edit-key").value.trim();
  const exam = document.getElementById("unit-edit-exam-date").value;
  const status = document.getElementById("unit-edit-status");
  if (!name) { status.textContent = "Name is required."; return; }
  status.textContent = "Saving…";
  try {
    await api(`/api/units/${id}`, { method: "PUT",
      body: { name, planner_key: key || null, exam_date: exam || null } });
    closeUnitEditModal();
    await loadUnitsSettings();
    await loadUnitSwitcher();
    _updateUnitSubtitles();
  } catch(e) {
    status.textContent = "Error: " + e.message;
  }
}

async function deleteUnit(btn, id) {
  armDelete(btn, async () => {
    await api(`/api/units/${id}`, { method: "DELETE" });
    if (_activeUnitId === id) {
      _activeUnitId = _units.find(u => u.id !== id)?.id || null;
      localStorage.setItem("activeUnitId", _activeUnitId);
    }
    await loadUnitsSettings();
    await loadUnitSwitcher();
  });
}
