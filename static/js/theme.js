// ── Utilities ─────────────────────────────────────────────────────────────────

function pctColor(pct) {
  // 0% → red (hue 0), 100% → green (hue 118), smooth HSL interpolation
  const hue = Math.round(pct * 1.18);
  return `hsl(${hue}, 68%, 38%)`;
}

function esc(str) {
  if (str == null) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function cap(str) {
  if (!str) return "";
  return str.charAt(0).toUpperCase() + str.slice(1);
}

// ── Theme ─────────────────────────────────────────────────────────────────────

function openSettings() {
  document.getElementById("settings-overlay").style.display = "";
  // Default settings unit to the active unit (or first unit)
  _settingsUnitId = _activeUnitId || (_units[0]?.id ?? null);
  const settingsSel = document.getElementById("settings-unit-sel");
  if (settingsSel && _settingsUnitId) settingsSel.value = _settingsUnitId;
  // Load the active settings tab content
  loadSettings();
  loadUnitsSettings();
}

function closeSettings() {
  document.getElementById("settings-overlay").style.display = "none";
}

function switchSettingsUnit(unitId) {
  _settingsUnitId = parseInt(unitId) || null;
  // Reload setup pane for the new settings unit (does NOT change the global active unit)
  loadSetup();
  const tab = _currentSettingsTab;
  if (tab === "sessions")     loadSessions();
  if (tab === "minor-topics") loadMinorTopicProgress();
  if (tab === "past-papers")  loadPastPapers();
}

function toggleTheme() {
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const next = isDark ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("theme", next);
  updateThemeButton(next);
  // Re-render chart with new colours if visible
  if (bloomChart) renderBloom();
  if (_masteryChart || _trendChart || _subjectsChart) renderPerfCharts();
}

function updateThemeButton(theme) {
  const btn = document.getElementById("theme-toggle");
  if (!btn) return;
  btn.textContent = theme === "dark" ? "☾" : "☀";
  btn.title = theme === "dark" ? "Switch to light mode" : "Switch to dark mode";
}

// Apply saved theme before first paint
(function () {
  const saved = localStorage.getItem("theme") || "light";
  document.documentElement.setAttribute("data-theme", saved);
  document.addEventListener("DOMContentLoaded", () => updateThemeButton(saved));
})();
