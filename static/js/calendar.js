// ── Calendar ──────────────────────────────────────────────────────────────────

// Displayed month, as a Date pinned to the 1st. Defaults to current AEST month.
let _calMonth = (() => {
  const [y, m] = todayAEST().split("-").map(Number);
  return new Date(y, m - 1, 1);
})();

function fmtDuration(seconds) {
  seconds = Math.round(seconds || 0);
  if (seconds <= 0) return "0m";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h && m) return `${h}h ${m}m`;
  if (h)      return `${h}h`;
  if (m)      return `${m}m`;
  return `${seconds}s`;
}

function calShiftMonth(delta) {
  _calMonth = new Date(_calMonth.getFullYear(), _calMonth.getMonth() + delta, 1);
  loadCalendar();
}

function calGoToday() {
  const [y, m] = todayAEST().split("-").map(Number);
  _calMonth = new Date(y, m - 1, 1);
  loadCalendar();
}

async function loadCalendar() {
  renderCalHeatmap();   // independent of the displayed month — last 12 weeks
  const monthStr = `${_calMonth.getFullYear()}-${String(_calMonth.getMonth() + 1).padStart(2, "0")}`;
  document.getElementById("cal-month-label").textContent =
    _calMonth.toLocaleDateString("en-AU", { month: "long", year: "numeric" });

  const grid = document.getElementById("cal-grid");
  grid.innerHTML = `<div class="cal-loading">Loading…</div>`;

  let data;
  try {
    data = await api(`/api/activity/calendar?month=${monthStr}`);
  } catch (e) {
    grid.innerHTML = `<div class="cal-loading">Error: ${e.message}</div>`;
    return;
  }

  renderCalSummary(data.summary || {});
  renderCalGrid(data.days || {});
}

function renderCalSummary(s) {
  const el = document.getElementById("cal-summary");
  const cards = [
    { label: "Day streak",        value: `${s.streak || 0}`,            sub: s.streak === 1 ? "day" : "days" },
    { label: "Active days",       value: `${s.active_days || 0}`,       sub: "all time" },
    { label: "Questions done",    value: `${s.total_questions || 0}`,   sub: "all time" },
    { label: "Time in app",       value: fmtDuration(s.total_seconds),  sub: "all time" },
  ];
  el.innerHTML = cards.map(c => `
    <div class="cal-stat">
      <div class="cal-stat-value">${c.value}</div>
      <div class="cal-stat-label">${c.label}</div>
      <div class="cal-stat-sub">${c.sub}</div>
    </div>`).join("");
}

function renderCalGrid(days) {
  const grid = document.getElementById("cal-grid");
  const year  = _calMonth.getFullYear();
  const month = _calMonth.getMonth();           // 0-based
  const first = new Date(year, month, 1);
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const startWeekday = first.getDay();          // 0 = Sun
  const today = todayAEST();

  // Scale question counts to a heat level for subtle shading.
  const maxQ = Math.max(1, ...Object.values(days).map(d => d.questions || 0));

  const weekdays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  let html = weekdays.map(w => `<div class="cal-weekday">${w}</div>`).join("");

  // Leading blanks
  for (let i = 0; i < startWeekday; i++) html += `<div class="cal-cell cal-empty"></div>`;

  for (let d = 1; d <= daysInMonth; d++) {
    const iso = `${year}-${String(month + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const info = days[iso] || { questions: 0, seconds: 0 };
    const q = info.questions || 0;
    const secs = info.seconds || 0;
    const heat = q > 0 ? Math.min(4, Math.ceil(q / maxQ * 4)) : 0;
    const isToday = iso === today;
    const isFuture = iso > today;

    html += `
      <div class="cal-cell heat-${heat}${isToday ? " cal-today" : ""}${isFuture ? " cal-future" : ""}">
        <div class="cal-daynum">${d}</div>
        ${q > 0 ? `<div class="cal-q">${q} <span>Q</span></div>` : ``}
        ${secs > 0 ? `<div class="cal-time">${fmtDuration(secs)}</div>` : ``}
      </div>`;
  }

  grid.innerHTML = html;
}

// ── App time tracking (heartbeat) ─────────────────────────────────────────────
// Counts real elapsed wall-clock time while the tab is visible, ignoring long
// gaps (machine sleep / backgrounded tab) so totals stay honest. Buffered locally
// and flushed to the server periodically and on tab hide / unload.

let _activityPendingMs = 0;
let _activityLastTick  = Date.now();

setInterval(() => {
  const now = Date.now();
  const elapsed = now - _activityLastTick;
  _activityLastTick = now;
  // Only count short, foreground intervals (< 60s guards against sleep/throttle).
  if (document.visibilityState === "visible" && elapsed > 0 && elapsed < 60000) {
    _activityPendingMs += elapsed;
  }
}, 15000);

async function flushActivity(useBeacon = false) {
  const secs = Math.floor(_activityPendingMs / 1000);
  if (secs < 1) return;
  _activityPendingMs -= secs * 1000;
  const payload = { seconds: secs };
  if (useBeacon && navigator.sendBeacon) {
    navigator.sendBeacon(
      "/api/activity/ping",
      new Blob([JSON.stringify(payload)], { type: "application/json" })
    );
    return;
  }
  try {
    await api("/api/activity/ping", { method: "POST", body: payload });
  } catch (e) {
    _activityPendingMs += secs * 1000;   // put it back; retry next flush
  }
}

setInterval(() => flushActivity(false), 60000);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") {
    _activityLastTick = Date.now();
    flushActivity(true);
  } else {
    _activityLastTick = Date.now();      // reset so hidden time isn't counted
  }
});
window.addEventListener("beforeunload", () => flushActivity(true));


// ── 12-week consistency heatmap (GitHub-style) ────────────────────────────────

const _HM_WEEKS = 26;   // half a year of columns

async function renderCalHeatmap() {
  const el = document.getElementById("cal-heatmap");
  if (!el) return;

  // Window: 12 full weeks ending this week (Sun-start to match the month grid).
  const today = new Date(todayAEST() + "T00:00:00");
  const end   = new Date(today);
  end.setDate(end.getDate() + (6 - end.getDay()));        // end of current week (Sat)
  const start = new Date(end);
  start.setDate(start.getDate() - (_HM_WEEKS * 7 - 1));   // inclusive window

  // Fetch the months covering the window (the API is per-month).
  const months = new Set();
  for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
    months.add(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`);
  }
  let days = {};
  try {
    const results = await Promise.all(
      [...months].map(m => api(`/api/activity/calendar?month=${m}`)));
    for (const r of results) Object.assign(days, r.days || {});
  } catch (e) {
    el.innerHTML = '<div class="empty">Couldn\'t load activity.</div>';
    return;
  }

  const iso = d => d.toLocaleDateString("en-CA");
  const level = q => q === 0 ? 0 : q < 100 ? 1 : q < 300 ? 2 : q < 600 ? 3 : 4;

  // Build columns (weeks) of 7 cells (Sun..Sat).
  let cols = "";
  const monthLabels = [];
  for (let w = 0; w < _HM_WEEKS; w++) {
    let cells = "";
    for (let dow = 0; dow < 7; dow++) {
      const d = new Date(start);
      d.setDate(d.getDate() + w * 7 + dow);
      const key = iso(d);
      if (d > today) { cells += '<div class="hm-cell hm-future"></div>'; continue; }
      const info = days[key] || { questions: 0, seconds: 0 };
      const lv = level(info.questions);
      const tip = `${key} — ${info.questions} questions` +
                  (info.seconds ? ` · ${fmtDuration(info.seconds)}` : "");
      const isToday = key === todayAEST() ? " hm-today" : "";
      cells += `<div class="hm-cell hm-l${lv}${isToday}" title="${tip}"></div>`;
    }
    // Month label above the first week that starts a new month
    const wkStart = new Date(start);
    wkStart.setDate(wkStart.getDate() + w * 7);
    const label = (w === 0 || wkStart.getDate() <= 7)
      ? wkStart.toLocaleDateString("en-AU", { month: "short" }) : "";
    monthLabels.push(label);
    cols += `<div class="hm-week">${cells}</div>`;
  }

  el.innerHTML = `
    <div class="hm-months">${monthLabels.map(l => `<span>${l}</span>`).join("")}</div>
    <div class="hm-body">
      <div class="hm-dows"><span>Mon</span><span>Wed</span><span>Fri</span></div>
      <div class="hm-grid">${cols}</div>
    </div>
    <div class="hm-legend">
      <span>Less</span>
      <div class="hm-cell hm-l0"></div><div class="hm-cell hm-l1"></div>
      <div class="hm-cell hm-l2"></div><div class="hm-cell hm-l3"></div>
      <div class="hm-cell hm-l4"></div>
      <span>More</span>
    </div>`;
}
