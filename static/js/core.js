// ── Timezone helpers ──────────────────────────────────────────────────────────
// All deadline date comparisons must use AEST (Australia/Sydney), not UTC.
// new Date().toISOString() gives UTC date which can be yesterday from AEST perspective.

function todayAEST() {
  return new Date().toLocaleDateString('en-CA', { timeZone: 'Australia/Sydney' });
}

function dateToAEST(d) {
  return new Date(d).toLocaleDateString('en-CA', { timeZone: 'Australia/Sydney' });
}

function calendarDayDiff(dueDateStr) {
  // Returns integer calendar-day difference between a YYYY-MM-DD due date and today (AEST).
  // Both sides normalised to UTC midnight so the division is always exact.
  return Math.round(
    (Date.parse(dueDateStr + 'T00:00:00Z') - Date.parse(todayAEST() + 'T00:00:00Z')) / 86400000
  );
}

// ── API helpers ───────────────────────────────────────────────────────────────

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (!res.ok) throw new Error(await res.text());
  if (res.status === 204) return null;
  return res.json();
}

// ── State ─────────────────────────────────────────────────────────────────────

let subjects          = [];
let bloomChart        = null;
let currentBrief      = null;

// Unit switcher state
let _units        = [];
let _activeUnitId = parseInt(localStorage.getItem('activeUnitId')) || null;
let _settingsUnitId = null; // unit currently viewed in settings (independent of active unit)

let _focusPlannerData     = null;
let _selectedFocusTopics  = [];   // [{id, name, outcome_name, subject_name, topic_name, bloom_level, accuracy, avg_conf}]
let _allPickerTopics      = {};   // id -> topic object (for picker lookups)
let _focusBriefText       = "";
let _focusPickerOpen      = false;
let _topicPrompts         = {};   // index → prompt text
