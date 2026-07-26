// ── WAM Calculator ────────────────────────────────────────────────────────────
// Units (credit points) → assessments (weight + mark; blank mark = pending).
// Math:
//   unit secured  = Σ(mark·weight)/100 over completed assessments
//   unit mark(x)  = secured + remaining_weight·x/100   (x = avg on remaining)
//   WAM(x)        = Σ(unit_mark·cp) / Σcp
//   required x for target WAM T:
//     x = (T·Σcp − Σ(secured_u·cp_u)) / Σ(rw_u/100·cp_u)

let _wamUnits = [];
let _wamSaveTimers = {};

// Macquarie grade bands
const WAM_BANDS = [
  { label: "HD", min: 85 },
  { label: "D",  min: 75 },
  { label: "Cr", min: 65 },
  { label: "P",  min: 50 },
];

async function loadWam() {
  _wamUnits = await api("/api/wam/units");
  renderWam();
}

// ── Per-unit math ─────────────────────────────────────────────────────────────

function wamUnitStats(u) {
  let secured = 0, doneWeight = 0, remWeight = 0;
  for (const a of u.assessments) {
    if (a.mark != null) { secured += a.mark * a.weight / 100; doneWeight += a.weight; }
    else                { remWeight += a.weight; }
  }
  const totalWeight = doneWeight + remWeight;
  const current = doneWeight > 0 ? secured / doneWeight * 100 : null; // avg so far
  return {
    secured: secured,                 // locked-in unit marks (out of 100)
    maxPossible: secured + remWeight, // if you ace everything left
    doneWeight, remWeight, totalWeight, current,
  };
}

// Required average on this unit's remaining assessments for a target unit mark.
// null = no remaining weight. Returns number (may exceed 100 or be <= 0).
function wamRequiredFor(u, target) {
  const s = wamUnitStats(u);
  if (s.remWeight <= 0) return null;
  return (target - s.secured) / s.remWeight * 100;
}

// ── Overall WAM solver ────────────────────────────────────────────────────────

function wamOverall(targetWam) {
  let cpTotal = 0, securedCp = 0, remCp = 0, currentCp = 0, anyMarks = false;
  for (const u of _wamUnits) {
    const s = wamUnitStats(u);
    cpTotal   += u.credit_points;
    securedCp += s.secured * u.credit_points;
    remCp     += (s.remWeight / 100) * u.credit_points;
    // projected current WAM treats each unit's done-so-far average as its mark
    if (s.current != null) { currentCp += s.current * u.credit_points; anyMarks = true; }
    else                   { currentCp += 0; }
  }
  const currentWam = anyMarks
    ? _wamUnits.reduce((t, u) => {
        const s = wamUnitStats(u);
        return t + (s.current ?? 0) * u.credit_points;
      }, 0) / (cpTotal || 1)
    : null;
  const maxWam = cpTotal ? (securedCp + remCp * 100) / cpTotal : null;
  const required = remCp > 0 ? (targetWam * cpTotal - securedCp) / remCp : null;
  return { cpTotal, currentWam, maxWam, required };
}

// ── Rendering ─────────────────────────────────────────────────────────────────

function renderWam() {
  renderWamSummary();
  const el = document.getElementById("wam-units");
  if (!_wamUnits.length) {
    el.innerHTML = '<div class="empty" style="padding:24px 0">No units yet — add your first unit below, then list its assessments and weightings.</div>';
    return;
  }
  el.innerHTML = _wamUnits.map(u => {
    const s = wamUnitStats(u);
    const weightWarn = Math.abs(s.totalWeight - 100) > 0.01 && u.assessments.length
      ? `<span class="wam-weight-warn" title="Assessment weights should total 100%">weights: ${fmtNum(s.totalWeight)}%</span>` : "";

    const rows = u.assessments.map(a => `
      <div class="wam-arow" data-aid="${a.id}">
        <input class="wam-ainput wam-aname" value="${esc(a.name)}"
               onchange="wamPatchAssessment(${a.id}, {name: this.value})">
        <div class="wam-afield">
          <input class="wam-ainput" type="number" min="0" max="100" step="0.5" value="${a.weight}"
                 onchange="wamPatchAssessment(${a.id}, {weight: parseFloat(this.value) || 0})">
          <span class="wam-aunit">% wt</span>
        </div>
        <div class="wam-afield">
          <input class="wam-ainput ${a.mark == null ? "wam-pending" : ""}" type="number" min="0" max="100" step="0.5"
                 value="${a.mark ?? ""}" placeholder="—"
                 onchange="wamSetMark(${a.id}, this.value)">
          <span class="wam-aunit">mark</span>
        </div>
        <button class="btn btn-ghost wam-adel" onclick="wamDeleteAssessment(${a.id})">✕</button>
      </div>`).join("");

    // grade-band chips: what's needed on remaining work for each band
    const chips = s.remWeight > 0 ? WAM_BANDS.map(b => {
      const need = wamRequiredFor(u, b.min);
      let cls = "wam-chip", text;
      if (need <= 0)        { cls += " wam-chip--secured"; text = `${b.label} secured ✓`; }
      else if (need > 100)  { cls += " wam-chip--gone";    text = `${b.label} out of reach`; }
      else                  { text = `${b.label}: need ${fmtNum(need)}%`;
                              if (need > 85) cls += " wam-chip--hard"; }
      return `<span class="${cls}">${text}</span>`;
    }).join("") : `<span class="wam-chip wam-chip--final">Final mark: ${fmtNum(s.secured)}</span>`;

    return `
    <div class="card wam-unit-card">
      <div class="wam-unit-head">
        <input class="wam-unit-name" value="${esc(u.name)}"
               onchange="wamPatchUnit(${u.id}, {name: this.value})">
        <div class="wam-afield">
          <input class="wam-ainput" type="number" min="1" max="100" step="1" value="${u.credit_points}"
                 onchange="wamPatchUnit(${u.id}, {credit_points: parseFloat(this.value) || 10})">
          <span class="wam-aunit">cp</span>
        </div>
        ${weightWarn}
        <div class="wam-unit-stats">
          <span title="Marks already locked in">secured <strong>${fmtNum(s.secured)}</strong></span>
          <span title="If you score 100% on everything remaining">max <strong>${fmtNum(s.maxPossible)}</strong></span>
        </div>
        <button class="btn btn-ghost" onclick="wamDeleteUnit(${u.id}, '${esc(u.name)}')">✕</button>
      </div>
      <div class="wam-bar" title="green = secured, faded = still in play">
        <div class="wam-bar-secured" style="width:${Math.min(100, s.secured)}%"></div>
        <div class="wam-bar-remaining" style="width:${Math.min(100 - Math.min(100, s.secured), s.remWeight)}%"></div>
      </div>
      <div class="wam-arows">${rows}</div>
      <div class="wam-add-row wam-add-assessment">
        <input type="text" id="wam-new-aname-${u.id}" placeholder="Assessment e.g. Final exam" maxlength="80">
        <input type="number" id="wam-new-aweight-${u.id}" placeholder="wt %" min="0.5" max="100" step="0.5">
        <input type="number" id="wam-new-amark-${u.id}" placeholder="mark (blank if pending)" min="0" max="100" step="0.5">
        <button class="btn btn-ghost" onclick="wamAddAssessment(${u.id})">+ Add</button>
      </div>
      <div class="wam-chips">${chips}</div>
    </div>`;
  }).join("");
}

function renderWamSummary() {
  const el = document.getElementById("wam-summary");
  const target = parseFloat(document.getElementById("wam-target")?.value) || 75;
  if (!_wamUnits.length) { el.innerHTML = ""; return; }

  const o = wamOverall(target);
  let verdict;
  if (o.required == null) {
    verdict = `<span class="wam-chip wam-chip--final">All assessments completed — WAM is locked in</span>`;
  } else if (o.required <= 0) {
    verdict = `<span class="wam-chip wam-chip--secured">Target ${fmtNum(target)} already secured ✓</span>`;
  } else if (o.required > 100) {
    verdict = `<span class="wam-chip wam-chip--gone">Target ${fmtNum(target)} is out of reach (max possible ${fmtNum(o.maxWam)})</span>`;
  } else {
    verdict = `You need an average of <strong class="wam-required">${fmtNum(o.required)}%</strong> on all remaining assessments`;
  }

  el.innerHTML = `
    <div class="wam-verdict">${verdict}</div>
    <div class="wam-meta">
      ${o.currentWam != null ? `current average ${fmtNum(o.currentWam)}` : "no marks yet"}
      · max possible WAM ${fmtNum(o.maxWam)}
      · ${fmtNum(o.cpTotal)} credit points
    </div>`;
}

function fmtNum(x) {
  if (x == null || isNaN(x)) return "—";
  return (Math.round(x * 10) / 10).toString();
}

// ── Actions ───────────────────────────────────────────────────────────────────

async function wamAddUnit() {
  const nameEl = document.getElementById("wam-new-unit-name");
  const cpEl   = document.getElementById("wam-new-unit-cp");
  const name = nameEl.value.trim();
  if (!name) { nameEl.focus(); return; }
  await api("/api/wam/units", { method: "POST",
    body: { name, credit_points: parseFloat(cpEl.value) || 10 } });
  nameEl.value = "";
  await loadWam();
}

async function wamPatchUnit(id, patch) {
  await api(`/api/wam/units/${id}`, { method: "PATCH", body: patch });
  await loadWam();
}

async function wamDeleteUnit(id, name) {
  if (!confirm(`Delete ${name} and all its assessments?`)) return;
  await api(`/api/wam/units/${id}`, { method: "DELETE" });
  await loadWam();
}

async function wamAddAssessment(unitId) {
  const name   = document.getElementById(`wam-new-aname-${unitId}`).value.trim();
  const weight = parseFloat(document.getElementById(`wam-new-aweight-${unitId}`).value);
  const markRaw = document.getElementById(`wam-new-amark-${unitId}`).value;
  if (!name || !weight) return;
  const body = { name, weight };
  if (markRaw !== "") body.mark = parseFloat(markRaw);
  await api(`/api/wam/units/${unitId}/assessments`, { method: "POST", body });
  await loadWam();
}

async function wamPatchAssessment(id, patch) {
  await api(`/api/wam/assessments/${id}`, { method: "PATCH", body: patch });
  await loadWam();
}

async function wamSetMark(id, raw) {
  const body = raw === "" ? { clear_mark: true } : { mark: parseFloat(raw) };
  await api(`/api/wam/assessments/${id}`, { method: "PATCH", body });
  await loadWam();
}

async function wamDeleteAssessment(id) {
  await api(`/api/wam/assessments/${id}`, { method: "DELETE" });
  await loadWam();
}

// Live recalculation when the target changes (no save needed — view state only)
document.addEventListener("input", e => {
  if (e.target && e.target.id === "wam-target") renderWamSummary();
});
