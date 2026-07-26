// ── Performance charts (mastery donut, accuracy trend, subject bars) ──────────
// Reads design tokens from CSS variables so charts match the theme exactly and
// re-render correctly when the theme toggles (see theme.js).

let _masteryChart  = null;
let _trendChart    = null;
let _subjectsChart = null;

function _cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function _chartTheme() {
  const mono = "'JetBrains Mono', 'SFMono-Regular', Consolas, 'Courier New', monospace";
  return {
    font:  { family: mono, size: 11 },
    text:  _cssVar("--text-muted"),
    grid:  document.documentElement.getAttribute("data-theme") === "dark"
             ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.06)",
    tiers: {
      mastered: _cssVar("--primary"),
      strong:   document.documentElement.getAttribute("data-theme") === "dark" ? "#a3cfa3" : "#8fb791",
      building: _cssVar("--amber"),
      weak:     _cssVar("--red"),
      untested: document.documentElement.getAttribute("data-theme") === "dark" ? "#55504a" : "#d8d0b8",
    },
  };
}

// Same tier rules as the backend mastery model (>=10 Q to prove a topic).
function _chartTier(qc, acc) {
  if (!qc) return "untested";
  if (acc == null || acc < 70) return "weak";
  if (qc < 10) return "building";
  return acc >= 85 ? "mastered" : "strong";
}

async function renderPerfCharts() {
  const unitParam = _activeUnitId ? `?unit_id=${_activeUnitId}` : "";
  const [topics, sessions] = await Promise.all([
    api(`/api/minor-topics/all${unitParam}`),
    api(`/api/dashboard/notebook-sessions${unitParam}`),
  ]);
  _renderMasteryDonut(topics);
  _renderTrendLine(sessions);
  _renderSubjectBars(topics);
}

// ── Mastery donut with center readiness label ─────────────────────────────────

function _renderMasteryDonut(topics) {
  const el = document.getElementById("mastery-donut");
  if (!el) return;
  const t = _chartTheme();

  const counts = { mastered: 0, strong: 0, building: 0, weak: 0, untested: 0 };
  for (const m of topics) {
    counts[_chartTier(m.question_count || 0, m.accuracy)]++;
  }
  const total = topics.length || 1;
  const ready = Math.round(((counts.mastered + counts.strong) / total) * 100);

  const order  = ["mastered", "strong", "building", "weak", "untested"];
  const labels = ["Mastered", "Strong", "Building", "Weak", "Untested"];

  const centerText = {
    id: "centerText",
    afterDraw(chart) {
      const { ctx, chartArea } = chart;
      const cx = (chartArea.left + chartArea.right) / 2;
      const cy = (chartArea.top + chartArea.bottom) / 2;
      ctx.save();
      ctx.textAlign = "center";
      ctx.font = `700 26px ${t.font.family}`;
      ctx.fillStyle = _cssVar("--text");
      ctx.fillText(`${ready}%`, cx, cy - 2);
      ctx.font = `500 10px ${t.font.family}`;
      ctx.fillStyle = t.text;
      ctx.fillText("EXAM READY", cx, cy + 16);
      ctx.restore();
    },
  };

  if (_masteryChart) _masteryChart.destroy();
  _masteryChart = new Chart(el, {
    type: "doughnut",
    data: {
      labels,
      datasets: [{
        data: order.map(k => counts[k]),
        backgroundColor: order.map(k => t.tiers[k]),
        borderColor: _cssVar("--surface"),
        borderWidth: 2,
        hoverOffset: 6,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: "68%",
      plugins: {
        legend: {
          position: "bottom",
          labels: { color: t.text, font: t.font, boxWidth: 10, boxHeight: 10, padding: 12 },
        },
        tooltip: {
          callbacks: {
            label: (c) => ` ${c.label}: ${c.parsed} topic${c.parsed === 1 ? "" : "s"}`,
          },
        },
      },
    },
    plugins: [centerText],
  });
}

// ── Accuracy trend over time ──────────────────────────────────────────────────

function _renderTrendLine(sessions) {
  const el = document.getElementById("accuracy-trend");
  if (!el) return;
  const t = _chartTheme();

  // Daily weighted average accuracy (weighted by question count), oldest → newest.
  const byDay = {};
  for (const s of sessions) {
    const day = (s.created_at || "").slice(0, 10);
    if (!day || s.total == null) continue;
    const d = byDay[day] ??= { correct: 0, total: 0 };
    d.correct += s.correct;
    d.total   += s.total;
  }
  const days = Object.keys(byDay).sort().slice(-45);  // last ~6 weeks of study days
  const data = days.map(d => Math.round((byDay[d].correct / byDay[d].total) * 1000) / 10);
  const labels = days.map(d => d.slice(5).replace("-", "/"));  // MM/DD

  const grad = el.getContext("2d").createLinearGradient(0, 0, 0, 220);
  const p = _cssVar("--primary");
  grad.addColorStop(0, p + "55");
  grad.addColorStop(1, p + "00");

  if (_trendChart) _trendChart.destroy();
  _trendChart = new Chart(el, {
    type: "line",
    data: {
      labels,
      datasets: [{
        label: "Daily accuracy",
        data,
        borderColor: p,
        backgroundColor: grad,
        fill: true,
        tension: 0.35,
        pointRadius: data.length > 25 ? 0 : 3,
        pointHoverRadius: 4,
        pointBackgroundColor: p,
        borderWidth: 2,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (c) => {
              const day = days[c.dataIndex];
              const d = byDay[day];
              return ` ${c.parsed.y}%  (${d.correct}/${d.total} correct)`;
            },
          },
        },
      },
      scales: {
        x: {
          grid: { display: false },
          ticks: { color: t.text, font: t.font, maxTicksLimit: 10, maxRotation: 0 },
        },
        y: {
          min: 0, max: 100,
          grid: { color: t.grid },
          ticks: { color: t.text, font: t.font, callback: v => v + "%" },
        },
      },
    },
  });
}

// ── Per-subject mastery distribution (stacked horizontal bars) ────────────────

function _renderSubjectBars(topics) {
  const el = document.getElementById("subject-bars");
  if (!el) return;
  const t = _chartTheme();

  const order  = ["mastered", "strong", "building", "weak", "untested"];
  const labels = ["Mastered", "Strong", "Building", "Weak", "Untested"];

  const bySubject = {};
  for (const m of topics) {
    const subj = m.subject_name || "—";
    const s = bySubject[subj] ??= { mastered: 0, strong: 0, building: 0, weak: 0, untested: 0, total: 0 };
    s[_chartTier(m.question_count || 0, m.accuracy)]++;
    s.total++;
  }
  // Sort: least-ready subjects first so they draw the eye.
  const subjects = Object.keys(bySubject).sort((a, b) => {
    const ra = (bySubject[a].mastered + bySubject[a].strong) / bySubject[a].total;
    const rb = (bySubject[b].mastered + bySubject[b].strong) / bySubject[b].total;
    return ra - rb;
  });

  // Size the canvas to the number of subjects so bars stay readable.
  el.parentElement.style.height = Math.max(160, subjects.length * 34 + 60) + "px";

  if (_subjectsChart) _subjectsChart.destroy();
  _subjectsChart = new Chart(el, {
    type: "bar",
    data: {
      labels: subjects,
      datasets: order.map((k, i) => ({
        label: labels[i],
        data: subjects.map(s => bySubject[s][k]),
        backgroundColor: t.tiers[k],
        borderColor: _cssVar("--surface"),
        borderWidth: 1,
        borderRadius: 3,
        barPercentage: 0.7,
      })),
    },
    options: {
      indexAxis: "y",
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          position: "top",
          labels: { color: t.text, font: t.font, boxWidth: 10, boxHeight: 10, padding: 10 },
        },
        tooltip: {
          callbacks: {
            footer: (items) => {
              const s = bySubject[items[0].label];
              const ready = Math.round(((s.mastered + s.strong) / s.total) * 100);
              return `${ready}% exam ready · ${s.total} topics`;
            },
          },
        },
      },
      scales: {
        x: { stacked: true, grid: { color: t.grid }, ticks: { color: t.text, font: t.font, precision: 0 } },
        y: { stacked: true, grid: { display: false }, ticks: { color: t.text, font: t.font } },
      },
    },
  });
}

// ── Inline SVG sparkline (used on notebook cards) ─────────────────────────────

function sparklineSVG(values, { width = 110, height = 26 } = {}) {
  if (!values || values.length < 2) return "";
  const p = _cssVar("--primary");
  const min = 0, max = 100;
  const stepX = width / (values.length - 1);
  const pts = values.map((v, i) => {
    const x = i * stepX;
    const y = height - 2 - ((Math.max(min, Math.min(max, v)) - min) / (max - min)) * (height - 4);
    return [x.toFixed(1), y.toFixed(1)];
  });
  const line = pts.map(p2 => p2.join(",")).join(" ");
  const area = `0,${height} ${line} ${width},${height}`;
  const last = pts[pts.length - 1];
  return `<svg class="sparkline" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true">
    <polygon points="${area}" fill="${p}" opacity="0.13"/>
    <polyline points="${line}" fill="none" stroke="${p}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="${last[0]}" cy="${last[1]}" r="2.2" fill="${p}"/>
  </svg>`;
}

// ── Bloom ring gauges (pure CSS conic-gradient, no Chart.js) ──────────────────

function renderBloomRing(elId, pct) {
  const el = document.getElementById(elId);
  if (!el) return;
  if (pct == null) { el.style.display = "none"; return; }
  el.style.display = "";
  const colour = el.dataset.colour ? _cssVar(el.dataset.colour) : _cssVar("--primary");
  const track  = document.documentElement.getAttribute("data-theme") === "dark"
                   ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.07)";
  el.style.background = `conic-gradient(${colour} ${pct * 3.6}deg, ${track} 0deg)`;
}
