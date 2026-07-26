// ── Navigation ────────────────────────────────────────────────────────────────

const pages = {
  today:       { load: loadToday },
  calendar:    { load: loadCalendar },
  planner:     { load: loadPlanner },
  notebooks:   { load: loadNotebooks },
  session:     { load: loadSession },
  mistakes:    { load: loadMistakes },
  performance: { load: loadPerformance },
  review:      { load: loadReview },
  wam:         { load: loadWam },
};

// Pages that are global (not unit-scoped) — unit switcher is hidden on these
const GLOBAL_PAGES = new Set(["today", "calendar", "wam"]);

function navigateTo(page) {
  document.querySelectorAll("nav a").forEach(a => a.classList.remove("active"));
  document.querySelectorAll(".page").forEach(p => p.classList.remove("active"));
  const link = document.querySelector(`nav a[data-page="${page}"]`);
  if (link) link.classList.add("active");
  document.getElementById(`page-${page}`)?.classList.add("active");
  localStorage.setItem("activePage", page);

  // Show/hide the unit switcher bar based on whether the page is unit-scoped
  const bar = document.getElementById("unit-switcher-bar");
  const nav = document.querySelector("nav");
  const isGlobal = GLOBAL_PAGES.has(page);
  if (bar) bar.style.display = isGlobal ? "none" : "";
  if (nav) nav.style.top = isGlobal ? "58px" : "96px";

  pages[page]?.load();
}

document.querySelectorAll("nav a[data-page]").forEach(link => {
  link.addEventListener("click", () => navigateTo(link.dataset.page));
});
// ── Init ──────────────────────────────────────────────────────────────────────

(async function init() {
  // Load units first so the switcher is ready before any page loads
  await loadUnitSwitcher();
  _updateUnitSubtitles();

  const saved = localStorage.getItem("activePage");
  const validPage = saved && pages[saved] ? saved : "session";
  navigateTo(validPage);
})();
