/* GRC Automator dashboard — vanilla JS, no build step. */
"use strict";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const STATUS_COLORS = {
  implemented: "#2fbf71",
  partial: "#f0a72e",
  planned: "#4f8ef7",
  not_implemented: "#e5484d",
  not_applicable: "#6b7690",
};

const BAND_COLORS = { low: "#2fbf71", medium: "#f0a72e", high: "#f0782e", critical: "#e5484d" };

// Display labels for API status tokens. The raw token stays the CSS class
// (tests and styles depend on it); only the displayed text is capitalized.
const STATUS_LABELS = {
  implemented: "Implemented",
  partial: "Partially implemented",
  planned: "Planned",
  not_implemented: "Not implemented",
  not_applicable: "Not applicable",
};

function statusLabel(status) { return STATUS_LABELS[status] || status.replace(/_/g, " "); }

// Truncate long axis labels so radar point labels and bar ticks stay inside
// the canvas; full names remain available via tooltips and the domain table.
function shortLabel(text, max = 16) {
  return text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text;
}

// Two-line axis labels: split at word boundaries near `width` chars, maximum two
// lines; overflow is ellipsised on the second line. Chart.js tick callbacks accept
// arrays for multi-line ticks (docs/specs/dashboard-chart-polish.md §2).
function wrapLabel(text, width = 30) {
  if (text.length <= width) return text;
  const words = String(text).split(" ");
  let line1 = "";
  let i = 0;
  while (i < words.length && (!line1 || line1.length + 1 + words[i].length <= width)) {
    line1 = line1 ? `${line1} ${words[i]}` : words[i];
    i += 1;
  }
  const rest = words.slice(i).join(" ");
  if (!rest) return [line1]; // a single very long word — nothing to wrap at
  return [line1, rest.length > width ? `${rest.slice(0, width - 1).trimEnd()}…` : rest];
}

// Display labels for risk register statuses.
const RISK_STATUS_LABELS = { open: "Open", treating: "Treating", accepted: "Accepted", closed: "Closed" };
function riskStatusLabel(status) { return RISK_STATUS_LABELS[String(status).toLowerCase()] || String(status); }

// Display labels for corrective-action statuses (spec §9 vocabulary).
const ACTION_STATUS_LABELS = { open: "Open", in_progress: "In progress", completed: "Completed", cancelled: "Cancelled" };
function actionStatusLabel(status) { return ACTION_STATUS_LABELS[String(status).toLowerCase()] || String(status); }

async function api(path, options = {}) {
  const init = { headers: { "Content-Type": "application/json" }, ...options };
  if (init.body && typeof init.body !== "string") init.body = JSON.stringify(init.body);
  const res = await fetch(path, init);
  if (res.status === 204) return null;
  let data = null;
  try { data = await res.json(); } catch { /* non-JSON */ }
  if (!res.ok) {
    const detail = data && data.detail ? data.detail : `HTTP ${res.status}`;
    throw new Error(detail);
  }
  return data;
}

let toastTimer = null;
function toast(message, kind = "info") {
  const el = $("#toast");
  el.textContent = message;
  el.className = kind === "error" ? "error" : "";
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 4000);
}

function badge(text, cls) {
  const span = document.createElement("span");
  span.className = `badge ${cls}`;
  span.textContent = text;
  return span;
}

function statusBadge(status) { return badge(statusLabel(status), status); }

// Double-submit guard for mutation handlers: disables the clicked button while
// `fn` runs, so a fast double-click can't fire two requests (duplicate rows on
// create endpoints). Calls are ignored while the button is already disabled.
async function withBusy(btn, fn) {
  if (!btn) return fn();
  if (btn.disabled) return;
  btn.disabled = true;
  try {
    return await fn();
  } finally {
    btn.disabled = false;
  }
}

// For submit events: the explicit submitter when known (button click), else
// the form's first type="submit" button (Enter-key submits).
function submitButton(event) {
  return event.submitter || event.currentTarget.querySelector('button[type="submit"]');
}

// Grow a textarea to fit its content (used for evidence notes in tables).
function autoGrow(el) {
  el.style.height = "auto";
  el.style.height = `${el.scrollHeight}px`;
}

function cell(text) {
  const td = document.createElement("td");
  td.textContent = text == null ? "" : String(text);
  return td;
}

// Chart.js instances keyed by canvas id; always destroy before recreating.
const charts = {};
function makeChart(id, config) {
  if (charts[id]) { charts[id].destroy(); delete charts[id]; }
  const ctx = document.getElementById(id);
  if (!ctx) return null;
  charts[id] = new Chart(ctx, config);
  return charts[id];
}

const CHART_DEFAULTS = {
  color: "#93a0b8",
  borderColor: "rgba(42,53,80,0.9)",
  font: { family: "'Segoe UI', system-ui, -apple-system, 'Helvetica Neue', Arial, sans-serif" },
};
Chart.defaults.color = CHART_DEFAULTS.color;
Chart.defaults.borderColor = CHART_DEFAULTS.borderColor;
Chart.defaults.font.family = CHART_DEFAULTS.font.family;

// ---------------------------------------------------------------------------
// Global state
// ---------------------------------------------------------------------------

const state = {
  frameworks: [],          // from /api/frameworks
  assessments: [],         // from /api/assessments
  compliance: [],          // from /api/compliance (per-assessment entries)
  compExcluded: new Set(), // framework keys toggled off on the Compliance tab
  unified: null,           // cached /api/unified payload (catalog-level; static per server run)
  connections: null,       // cached /api/connections payload
  uniExcluded: new Set(),  // framework keys hidden as columns in the Unified View
  showStatements: false,   // Unified View row detail toggle
  uniFocus: null,          // { source, target } framework keys narrowing the grid to one pair
  uniSelected: null,       // { fw, id } row currently open in the Unified View detail panel
  currentAssessmentId: null,
  currentVendorId: null,
  evTargets: [],            // declared probe targets from /api/probes/targets
  evProbes: {},             // probe registry metadata (label/description/maps_to)
  evRuns: [],               // recent runs from /api/probes/runs
  evLatestResults: null,    // results of the most recent in-page run
  evLastRunByTarget: {},    // target id -> worst status seen in the latest run
};

let initialLoad = true;    // first dashboard render auto-selects latest assessment

// ---------------------------------------------------------------------------
// Tabs
// ---------------------------------------------------------------------------

function activateTab(name) {
  const btn = $(`.tab[data-tab="${name}"]`);
  if (!btn) return;
  $$(".tab").forEach((t) => {
    const on = t === btn;
    t.classList.toggle("active", on);
    // Keep aria-selected in step with the visual active state (ARIA tabs pattern).
    t.setAttribute("aria-selected", on ? "true" : "false");
  });
  $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${name}`));
  // Page-context title mirrors the active nav label (sidebar layout, v0.11).
  const label = btn.querySelector(".tab-label");
  if (label) $("#page-title").textContent = label.textContent;
  if (location.hash.slice(1) !== name) history.replaceState(null, "", `#${name}`);
}

$("#tabs").addEventListener("click", (event) => {
  const btn = event.target.closest(".tab");
  if (!btn) return;
  activateTab(btn.dataset.tab);
  // Compliance figures can change whenever assessments are edited elsewhere.
  if (btn.dataset.tab === "compliance") loadCompliance();
  ensureTabData(btn.dataset.tab);
});

// Catalog-level tabs fetch their payload once and cache it — the catalogs only
// change when the server restarts with new framework files.
function ensureTabData(name) {
  if (name === "unified") return loadUnified();
  if (name === "connections") return loadConnections();
  if (name === "evidence") return loadEvidence();
  if (name === "servicenow") return loadServicenow();
  // Audit is re-fetched on every activation, never cached: the log grows as
  // changes are made, so a stale view would misrepresent what just happened.
  if (name === "audit") return loadAudit();
  // Calendar is likewise re-fetched every time: obligations are user-recorded and
  // their next-due figures depend on today's date, so a cached view goes stale.
  if (name === "calendar") return loadCalendar();
  // Incidents too (spec: docs/specs/breach-notification.md §7): overdue/pending
  // states are derived against today's date, so a cached view would misrepresent urgency.
  if (name === "incidents") return loadIncidents();
  // Policies likewise (spec: docs/specs/policy-hub.md §7): review state is derived
  // against today's date with a single step forward, so a cached view goes stale.
  if (name === "policies") return loadPolicies();
}

// Deep links: opening /#risk lands directly on that tab; /#assessment/3 opens
// that assessment's detail view once boot has loaded the data.
let pendingAssessmentId = null;
const hashTarget = location.hash.slice(1);
if (hashTarget.startsWith("assessment/")) {
  const id = Number(hashTarget.slice("assessment/".length));
  if (Number.isInteger(id) && id > 0) pendingAssessmentId = id;
} else if (hashTarget.length > 1) {
  activateTab(hashTarget);
}

// ---------------------------------------------------------------------------
// Health / boot
// ---------------------------------------------------------------------------

async function boot() {
  // Heatmap legend swatches take their colours from BAND_COLORS — the same
  // source that colours the cells — via CSSOM writes, so the strict
  // style-src CSP (no inline style attributes) stays intact.
  for (const el of $$(".hm-swatch")) {
    el.style.background = BAND_COLORS[el.dataset.band] || "transparent";
  }
  try {
    const health = await api("/api/health");
    $("#version-chip").textContent = `v${health.version}`;
    const chip = $("#health-chip");
    if (health.basalt.reachable) {
      chip.textContent = `AI: online (${health.basalt.host}:${health.basalt.port})`;
      chip.className = "chip ok";
    } else {
      chip.textContent = `AI: offline (${health.basalt.host}:${health.basalt.port})`;
      chip.className = "chip warn";
    }
  } catch (err) {
    $("#health-chip").textContent = "server error";
    $("#health-chip").className = "chip warn";
  }

  await loadFrameworks();
  await loadAssessments();
  renderDashboardKpis();
  refreshDashboard();
  // Populate the remaining data-driven tabs so they are ready on first visit.
  await Promise.all([loadRisks(), loadVendors(), loadCompliance()]);

  // Deep links like /#unified or /#connections landed on a catalog tab before
  // its payload existed; fetch it now that boot has finished.
  ensureTabData(location.hash.slice(1));

  // Handle /#assessment/<id> deep links now that assessments are loaded.
  if (pendingAssessmentId !== null) {
    const id = pendingAssessmentId;
    pendingAssessmentId = null;
    activateTab("assessments");
    openAssessment(id);
  }
}

async function loadFrameworks() {
  state.frameworks = await api("/api/frameworks");
  for (const select of [$("#assess-framework"), $("#browse-framework"), $("#map-framework"), $("#chat-framework")]) {
    const placeholder = select.querySelector("option"); // keep first option if present
    select.innerHTML = "";
    if (placeholder && placeholder.value === "") select.appendChild(placeholder);
    for (const fw of state.frameworks) {
      const opt = document.createElement("option");
      opt.value = fw.key;
      opt.textContent = `${fw.name} (${fw.control_count})`;
      select.appendChild(opt);
    }
  }
  renderFrameworkCards();
  renderChatExamples();
}

async function loadAssessments() {
  state.assessments = await api("/api/assessments");
  renderAssessmentTable();
  renderAssessmentSelect();
  fillRiskSelects(); // risk form + candidate panel selects follow the register
}

// ---------------------------------------------------------------------------
// Compliance dashboard
// ---------------------------------------------------------------------------

async function loadCompliance() {
  try {
    const data = await api("/api/compliance");
    state.compliance = data.entries;
  } catch (err) {
    toast(err.message, "error");
    return;
  }
  renderCompStandardFilter();
  applyCompFilter();
}

// Per-standard on/off filtering: cards, table rows and the radar assessment
// options all reflect only the enabled standards. Exclusions are framework keys.
function filteredCompliance() {
  return state.compliance.filter((e) => !state.compExcluded.has(e.framework));
}

function renderCompStandardFilter() {
  const wrap = $("#comp-standard-filter");
  const row = $("#comp-standard-chips");
  // Standards appear/disappear as assessments are created or deleted; drop
  // stale exclusions so a re-added standard is never silently hidden.
  const present = new Set(state.compliance.map((e) => e.framework));
  for (const key of [...state.compExcluded]) {
    if (!present.has(key)) state.compExcluded.delete(key);
  }
  wrap.hidden = state.compliance.length === 0;
  row.innerHTML = "";
  // One chip per distinct standard, ordered by display name.
  const seen = new Set();
  const standards = [];
  for (const e of state.compliance) {
    if (!seen.has(e.framework)) { seen.add(e.framework); standards.push(e); }
  }
  standards.sort((a, b) => a.framework_name.localeCompare(b.framework_name));
  for (const s of standards) {
    const off = state.compExcluded.has(s.framework);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chip" + (off ? " off" : "");
    btn.setAttribute("aria-pressed", String(!off));
    btn.textContent = s.framework_name;
    btn.title = off
      ? `${s.framework_name} is excluded — click to include it.`
      : `${s.framework_name} is included — click to exclude it.`;
    btn.addEventListener("click", () => {
      if (state.compExcluded.has(s.framework)) state.compExcluded.delete(s.framework);
      else state.compExcluded.add(s.framework);
      renderCompStandardFilter();
      applyCompFilter();
    });
    row.appendChild(btn);
  }
}

function applyCompFilter() {
  const visible = filteredCompliance();
  renderComplianceCards(visible);
  renderComplianceTable(visible);
  renderCompAssessmentSelect(visible);
}

function isPartialScope(entry) {
  return entry.scope_status === "partial";
}

// Partial catalogs never quote a whole-standard percentage: the figure is
// always labelled as mapped-scope coverage of the portion we catalogued.
function complianceFigureLabel(entry) {
  return isPartialScope(entry) ? "Mapped-Scope Compliance %" : "Compliance %";
}

function renderComplianceCards(visible) {
  const grid = $("#compliance-cards");
  const empty = $("#compliance-empty");
  if (state.compliance.length === 0) {
    empty.textContent = "No assessments yet — create one on the Assessments tab.";
  } else if (visible.length === 0) {
    empty.textContent = "All standards are toggled off — enable at least one above to see results.";
  }
  empty.hidden = visible.length > 0;
  grid.innerHTML = "";
  for (const e of visible) {
    const card = document.createElement("div");
    card.className = "fw-card" + (isPartialScope(e) ? " partial" : "");
    card.innerHTML = `
      <h3></h3>
      <p class="meta comp-framework"></p>
      <p class="meta comp-scope"></p>
      <p class="comp-value"></p>
      <p class="meta comp-figure-label"></p>
      <p class="meta comp-meta"></p>`;
    $("h3", card).textContent = e.name;
    $(".comp-framework", card).textContent = `${e.framework_name} v${e.version}`;
    const scopeP = $(".comp-scope", card);
    scopeP.appendChild(badge(isPartialScope(e) ? "Mapped scope" : "Full catalog", isPartialScope(e) ? "partial" : "implemented"));
    scopeP.append(` ${e.scope_label}`);
    if (e.scope_detail) scopeP.title = e.scope_detail;
    $(".comp-value", card).textContent = `${e.summary.coverage_pct}%`;
    $(".comp-figure-label", card).textContent = complianceFigureLabel(e);
    const m = e.maturity || {};
    $(".comp-meta", card).textContent =
      `Maturity ${m.level === null ? "—" : `L${m.level} ${m.label}`} · ${e.summary.gap_count} open gaps · updated ${(e.updated_at || "").slice(0, 10)}`;
    grid.appendChild(card);
  }
}

function renderComplianceTable(visible) {
  const tbody = $("#compliance-table tbody");
  tbody.innerHTML = "";
  for (const e of visible) {
    const tr = document.createElement("tr");
    tr.appendChild(cell(e.name));
    tr.appendChild(cell(`${e.framework_name} v${e.version}`));
    const scopeTd = document.createElement("td");
    scopeTd.appendChild(badge(isPartialScope(e) ? "Mapped scope" : "Full catalog", isPartialScope(e) ? "partial" : "implemented"));
    if (e.scope_detail) scopeTd.title = e.scope_detail;
    tr.appendChild(scopeTd);
    tr.appendChild(cell(`${e.summary.by_status.implemented} / ${e.summary.assessable}`));
    const covTd = document.createElement("td");
    if (isPartialScope(e)) {
      // Amber badge keeps the mapped-scope caveat visible on every row.
      covTd.appendChild(badge(`Mapped-scope ${e.summary.coverage_pct}%`, "partial"));
    } else {
      covTd.textContent = `${e.summary.coverage_pct}%`;
    }
    tr.appendChild(covTd);
    const matTd = document.createElement("td");
    const m = e.maturity || {};
    if (m.level !== null && m.level !== undefined) {
      matTd.appendChild(badge(`L${m.level} ${m.label}`, m.level >= 3 ? "implemented" : "partial"));
    } else {
      matTd.textContent = "—";
    }
    tr.appendChild(matTd);
    tr.appendChild(cell((e.updated_at || "").slice(0, 10)));
    tbody.appendChild(tr);
  }
}

function renderCompAssessmentSelect(visible) {
  const select = $("#comp-assessment-select");
  const previous = select.value;
  select.innerHTML = '<option value="">— none —</option>';
  for (const e of visible) {
    const opt = document.createElement("option");
    opt.value = String(e.assessment_id);
    opt.textContent = `${e.name} (${e.framework_name})`;
    select.appendChild(opt);
  }
  // Keep a still-visible selection; otherwise default to the most recent entry.
  const valid = previous && visible.some((e) => String(e.assessment_id) === previous);
  select.value = valid ? previous : (visible.length ? String(visible[0].assessment_id) : "");
  renderCompRadar(select.value ? Number(select.value) : null);
}

$("#comp-assessment-select").addEventListener("change", (event) => {
  renderCompRadar(event.target.value ? Number(event.target.value) : null);
});

async function renderCompRadar(assessmentId) {
  const chip = $("#comp-overall");
  const empty = $("#comp-radar-empty");
  const chipsWrap = $("#comp-domain-chips");
  const info = $("#comp-domain-info");
  const drill = $("#comp-drilldown");
  chip.hidden = true;
  chipsWrap.innerHTML = "";
  info.textContent = "";
  drill.hidden = true;

  if (!assessmentId) {
    empty.hidden = false;
    if (charts["chart-comp-radar"]) { charts["chart-comp-radar"].destroy(); delete charts["chart-comp-radar"]; }
    return;
  }

  let maturity;
  try {
    maturity = await api(`/api/assessments/${assessmentId}/maturity`);
  } catch (err) {
    toast(err.message, "error");
    return;
  }

  const entry = state.compliance.find((e) => e.assessment_id === assessmentId);
  $("#comp-radar-title").textContent =
    `Current vs target by domain — ${entry ? entry.framework_name : maturity.framework_name}`;

  const overall = maturity.overall || {};
  if (overall.score !== null && overall.score !== undefined) {
    chip.hidden = false;
    chip.textContent = `Overall L${overall.level} ${overall.label} · score ${Number(overall.score).toFixed(2)} (${overall.assessed}/${overall.total} assessed)`;
    chip.className = "chip " + (overall.level >= 3 ? "ok" : "warn");
  }

  const domains = maturity.domains.filter((d) => d.score !== null);
  empty.hidden = domains.length > 0;
  if (!domains.length) {
    if (charts["chart-comp-radar"]) { charts["chart-comp-radar"].destroy(); delete charts["chart-comp-radar"]; }
    return;
  }

  // Executive radar: soft radial fill, crisp points, quiet gridlines. The fill
  // gradient is scriptable because the canvas geometry only exists after layout.
  const radarFill = (ctx) => {
    const chart = ctx && ctx.chart;
    const area = chart ? chart.chartArea : null;
    if (!chart || !area) return "rgba(79,142,247,0.25)";
    const cx = (area.left + area.right) / 2;
    const cy = (area.top + area.bottom) / 2;
    const g = chart.ctx.createRadialGradient(cx, cy, 8, cx, cy, Math.max(area.right - area.left, area.bottom - area.top) / 1.7);
    g.addColorStop(0, "rgba(79,142,247,0.06)");
    g.addColorStop(1, "rgba(79,142,247,0.32)");
    return g;
  };

  makeChart("chart-comp-radar", {
    type: "radar",
    data: {
      labels: domains.map((d) => shortLabel(d.domain)), // tooltip title carries the full name
      datasets: [
        {
          label: "Current",
          data: domains.map((d) => d.score * 5), // score is 0-1; radar axis is 0-5 levels
          borderColor: "#4f8ef7",
          backgroundColor: radarFill,
          borderWidth: 2.5,
          pointBackgroundColor: "#4f8ef7",
          pointBorderColor: "#0f1420",
          pointBorderWidth: 1.5,
          pointRadius: 3.5,
          pointHoverRadius: 6,
        },
        {
          label: "Target (level 4)",
          data: domains.map(() => 4),
          borderColor: "#2fbf71",
          backgroundColor: "transparent",
          borderWidth: 1.5,
          borderDash: [6, 4],
          pointRadius: 0,
          pointHoverRadius: 0,
        },
      ],
    },
    options: {
      scales: {
        r: {
          min: 0,
          max: 5,
          ticks: { stepSize: 1, backdropColor: "transparent", color: "#6b7690", font: { size: 10 } },
          grid: { color: "rgba(42,53,80,0.7)" },
          angleLines: { color: "rgba(42,53,80,0.7)" },
          pointLabels: { color: "#c3cde0", font: { size: 12, weight: 600 } },
        },
      },
      plugins: {
        legend: { position: "bottom", labels: { usePointStyle: true, boxWidth: 9, padding: 14 } }, // clicking a legend entry toggles its series
        tooltip: {
          backgroundColor: "rgba(23,30,46,0.95)",
          borderColor: "rgba(42,53,80,0.9)",
          borderWidth: 1,
          padding: 10,
          titleColor: "#e6ebf5",
          callbacks: {
            title: (items) => (items.length ? domains[items[0].dataIndex].domain : ""),
            label: (ctx) => {
              const d = domains[ctx.dataIndex];
              if (ctx.datasetIndex === 0) {
                return ` Current · L${d.level} ${d.label} · ${Number(ctx.raw).toFixed(2)} / 5 · ${d.assessed}/${d.total} assessed`;
              }
              return " Target · level 4";
            },
          },
        },
      },
      onClick: (evt, _elements, chart) => {
        const points = chart.getElementsAtEventForMode(evt, "nearest", { intersect: false }, true);
        if (!points.length) return;
        compDrillDown(domains[points[0].index].domain);
      },
    },
  });

  // Keyboard-accessible domain chips: canvas points cannot be focused, so each
  // domain also gets a real button (Tab to focus, Enter/Space or click to drill).
  for (const d of domains) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chip";
    btn.textContent = `${d.domain} · ${d.score.toFixed(2)}`;
    btn.title = `${d.assessed}/${d.total} assessed — level ${d.level} (${d.label}). Open this domain's gaps.`;
    const showInfo = () => {
      info.textContent = `${d.domain}: ${d.assessed}/${d.total} assessed · level ${d.level} (${d.label})${d.description ? ` — ${d.description}` : ""}`;
    };
    btn.addEventListener("mouseenter", showInfo);
    btn.addEventListener("focus", showInfo);
    btn.addEventListener("click", () => compDrillDown(d.domain));
    chipsWrap.appendChild(btn);
  }
}

async function compDrillDown(domain) {
  const assessmentId = $("#comp-assessment-select").value;
  if (!assessmentId) return;
  try {
    const gap = await api(`/api/assessments/${assessmentId}/gap`);
    const rows = (gap.gaps || []).filter((g) => g.group === domain);
    $("#comp-drilldown").hidden = false;
    $("#comp-drilldown-title").textContent = `${domain} — ${rows.length} open ${pluralize("gap")}`;
    const tbody = $("#comp-drilldown-table tbody");
    tbody.innerHTML = "";
    if (!rows.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 4;
      td.textContent = "No open gaps in this domain — nothing declared is missing or partial.";
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }
    for (const g of rows) {
      const tr = document.createElement("tr");
      tr.appendChild(cell(g.id));
      tr.appendChild(cell(g.title));
      const statusTd = document.createElement("td");
      statusTd.appendChild(statusBadge(g.status));
      tr.appendChild(statusTd);
      tr.appendChild(cell(g.evidence || "—"));
      tbody.appendChild(tr);
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

// ---------------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------------

function renderDashboardKpis() {
  const row = $("#kpi-row");
  row.innerHTML = "";
  const declared = state.assessments.reduce((sum, a) => sum + a.declared, 0);
  const kpis = [
    { label: "Frameworks loaded", value: state.frameworks.length, cls: "blue" },
    { label: "Assessments", value: state.assessments.length, cls: "" },
    { label: "Declared control states", value: declared, cls: "" },
  ];
  for (const kpi of kpis) {
    const div = document.createElement("div");
    div.className = `kpi ${kpi.cls}`;
    div.innerHTML = `<div class="value"></div><div class="label"></div>`;
    $(".value", div).textContent = kpi.value;
    $(".label", div).textContent = kpi.label;
    row.appendChild(div);
  }
}

function renderAssessmentSelect() {
  const select = $("#dash-assessment-select");
  const previous = state.currentAssessmentId;
  select.innerHTML = '<option value="">— none —</option>';
  for (const a of state.assessments) {
    const opt = document.createElement("option");
    opt.value = String(a.id);
    opt.textContent = `${a.name} — ${a.framework_name}`;
    select.appendChild(opt);
  }
  if (previous && state.assessments.some((a) => a.id === previous)) {
    select.value = String(previous);
  } else if (initialLoad && state.assessments.length > 0) {
    // First visit: open with the most recently updated assessment so the
    // dashboard shows real charts immediately.
    state.currentAssessmentId = state.assessments[0].id;
    select.value = String(state.currentAssessmentId);
  } else {
    select.value = "";
    state.currentAssessmentId = null;
  }
  initialLoad = false;
}

$("#dash-assessment-select").addEventListener("change", (event) => {
  state.currentAssessmentId = event.target.value ? Number(event.target.value) : null;
  refreshDashboard();
});

async function refreshDashboard() {
  renderPerStandardBars();
  renderUnifiedMaturity();
  if (!state.currentAssessmentId) {
    showDashboardEmpty();
    return;
  }
  try {
    const [gap, maturity] = await Promise.all([
      api(`/api/assessments/${state.currentAssessmentId}/gap`),
      api(`/api/assessments/${state.currentAssessmentId}/maturity`),
    ]);
    renderStatusDonut(gap);
    renderGroupBars(gap);
    renderMaturityRadar(maturity);
  } catch (err) {
    toast(err.message, "error");
  }
}

function showDashboardEmpty() {
  $("#donut-empty").hidden = false;
  $("#bars-empty").hidden = false;
  $("#radar-empty").hidden = false;
  $("#maturity-domain-table tbody").innerHTML = "";
  $("#radar-drilldown").hidden = true;
  if (charts["chart-status-donut"]) { charts["chart-status-donut"].destroy(); delete charts["chart-status-donut"]; }
  if (charts["chart-group-bars"]) { charts["chart-group-bars"].destroy(); delete charts["chart-group-bars"]; }
  if (charts["chart-maturity-radar"]) { charts["chart-maturity-radar"].destroy(); delete charts["chart-maturity-radar"]; }
}

function renderStatusDonut(gap) {
  const by = gap.summary.by_status;
  const labels = Object.keys(by).filter((k) => by[k] > 0);
  $("#donut-empty").hidden = labels.length > 0;
  if (!labels.length) return;
  const total = labels.reduce((sum, k) => sum + by[k], 0);
  makeChart("chart-status-donut", {
    type: "doughnut",
    data: {
      labels: labels.map(statusLabel),
      datasets: [{
        data: labels.map((k) => by[k]),
        backgroundColor: labels.map((k) => STATUS_COLORS[k]),
        borderWidth: 0,
      }],
    },
    options: {
      plugins: {
        legend: {
          position: "bottom",
          // Legend entries carry per-status counts; tooltips keep the plain label.
          labels: {
            generateLabels(chart) {
              const ds = chart.data.datasets[0];
              return chart.data.labels.map((label, i) => ({
                text: `${label} (${ds.data[i]})`,
                fillStyle: ds.backgroundColor[i],
                strokeStyle: ds.backgroundColor[i],
                lineWidth: 0,
                hidden: !chart.getDataVisibility(i),
                index: i,
              }));
            },
          },
        },
      },
      cutout: "62%",
    },
    // Inline plugin: declared-control total in the donut hole. Read-time
    // arithmetic over the same by_status counts the legend shows — nothing
    // is stored or inferred.
    plugins: [{
      id: "donut-center-total",
      afterDraw(chart) {
        const arc = chart.getDatasetMeta(0).data[0];
        if (!arc) return;
        const ctx = chart.ctx;
        ctx.save();
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillStyle = "#e6ebf5";
        ctx.font = `700 22px ${CHART_DEFAULTS.font.family}`;
        ctx.fillText(String(total), arc.x, arc.y - 9);
        ctx.fillStyle = "#8b96ad";
        ctx.font = `11px ${CHART_DEFAULTS.font.family}`;
        ctx.fillText("controls", arc.x, arc.y + 11);
        ctx.restore();
      },
    }],
  });
}

function renderGroupBars(gap) {
  const groups = gap.groups.filter((g) => g.coverage_pct !== null);
  $("#bars-empty").hidden = groups.length > 0;
  if (!groups.length) return;
  const names = groups.map((g) => g.group);
  makeChart("chart-group-bars", {
    type: "bar",
    data: {
      labels: names,
      datasets: [{
        label: "Coverage %",
        data: groups.map((g) => g.coverage_pct),
        backgroundColor: "#4f8ef7",
        borderRadius: 3,
      }],
    },
    options: {
      indexAxis: "y",
      scales: {
        x: { min: 0, max: 100, title: { display: true, text: "weighted coverage %" } },
        // Long group names wrap to two lines at word boundaries; the tooltip still
        // carries the full name (docs/specs/dashboard-chart-polish.md §2).
        y: { ticks: { callback(value) { return wrapLabel(this.getLabelForValue(value)); } } },
      },
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { title: (items) => (items.length ? names[items[0].dataIndex] : "") } },
      },
    },
  });
}

function renderMaturityRadar(maturity) {
  const domains = maturity.domains.filter((d) => d.score !== null);
  // A radar needs at least three axes to read as one — below that it collapses to
  // a sliver that implies more than it shows (docs/specs/dashboard-chart-polish.md §3).
  const drawn = domains.length >= 3;
  $("#radar-empty").hidden = drawn;
  $("#chart-maturity-radar").hidden = !drawn;
  if (!drawn) {
    $("#radar-empty").textContent = domains.length === 0
      ? "Select an assessment with declared control states to see maturity by domain."
      : "The radar needs at least three scored domains — declare more control states to draw it. The Domains table lists what is scored so far.";
    if (charts["chart-maturity-radar"]) { charts["chart-maturity-radar"].destroy(); delete charts["chart-maturity-radar"]; }
  }
  $("#radar-title").textContent = `Maturity by domain — ${maturity.framework_name} (current vs target)`;

  // Domain table (also the drill-down entry point).
  const tbody = $("#maturity-domain-table tbody");
  tbody.innerHTML = "";
  for (const d of maturity.domains) {
    const tr = document.createElement("tr");
    tr.appendChild(cell(d.domain));
    tr.appendChild(cell(`${d.assessed}/${d.total}`));
    tr.appendChild(cell(d.score === null ? "—" : d.score.toFixed(2)));
    const levelTd = document.createElement("td");
    if (d.level !== null) levelTd.appendChild(badge(`L${d.level} ${d.label}`, d.level >= 3 ? "implemented" : d.level >= 1 ? "partial" : "not_implemented"));
    else levelTd.textContent = "—";
    tr.appendChild(levelTd);
    if (d.score !== null) {
      tr.classList.add("clickable");
      tr.addEventListener("click", () => drillDownDomain(d.domain));
    }
    tbody.appendChild(tr);
  }

  if (!drawn) return; // empty note + domain table above are the honest view
  makeChart("chart-maturity-radar", {
    type: "radar",
    data: {
      labels: domains.map((d) => shortLabel(d.domain)), // tooltip title carries the full name
      datasets: [
        {
          label: "Current",
          data: domains.map((d) => d.score * 5), // score is 0-1; radar axis is 0-5 levels
          borderColor: "#4f8ef7",
          backgroundColor: "rgba(79,142,247,0.25)",
          pointBackgroundColor: "#4f8ef7",
        },
        {
          label: "Target (level 4)",
          data: domains.map(() => 4),
          borderColor: "#2fbf71",
          backgroundColor: "transparent",
          borderDash: [6, 4],
          pointRadius: 0,
        },
      ],
    },
    options: {
      scales: {
        r: {
          min: 0,
          max: 5,
          ticks: { stepSize: 1, backdropColor: "transparent", color: "#6b7690", font: { size: 10 } },
          grid: { color: "rgba(42,53,80,0.7)" },
          angleLines: { color: "rgba(42,53,80,0.7)" },
          pointLabels: { color: "#c3cde0", font: { size: 11, weight: 600 } },
        },
      },
      plugins: {
        legend: { position: "bottom", labels: { usePointStyle: true, boxWidth: 9, padding: 14 } },
        tooltip: { callbacks: { title: (items) => (items.length ? domains[items[0].dataIndex].domain : "") } },
      },
    },
  });
}

async function drillDownDomain(domain) {
  const assessment = state.assessments.find((a) => a.id === state.currentAssessmentId);
  if (!assessment) return;
  try {
    const controls = await api(
      `/api/frameworks/${assessment.framework}/controls?group=${encodeURIComponent(domain)}`
    );
    // Fetch declared states for the assessment to annotate statuses.
    const detail = await api(`/api/assessments/${assessment.id}`);
    const statesById = Object.fromEntries(detail.states.map((s) => [s.control_id, s.status]));

    $("#radar-drilldown").hidden = false;
    $("#drilldown-title").textContent = `${domain} — ${controls.length} controls`;
    const tbody = $("#drilldown-table tbody");
    tbody.innerHTML = "";
    for (const c of controls) {
      const tr = document.createElement("tr");
      tr.appendChild(cell(c.id));
      tr.appendChild(cell(c.title));
      const statusTd = document.createElement("td");
      const status = statesById[c.id];
      if (status) statusTd.appendChild(statusBadge(status));
      else statusTd.textContent = "unassessed";
      tr.appendChild(statusTd);
      tbody.appendChild(tr);
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

async function renderPerStandardBars() {
  const canvasBox = $("#chart-per-standard").parentElement;
  $("#perstd-empty").hidden = state.assessments.length > 0;
  if (!state.assessments.length) {
    if (charts["chart-per-standard"]) { charts["chart-per-standard"].destroy(); delete charts["chart-per-standard"]; }
    return;
  }
  try {
    const gaps = await Promise.all(
      state.assessments.map((a) => api(`/api/assessments/${a.id}/gap`).catch(() => null))
    );
    // Failed gap fetches are dropped from the chart — say so instead of
    // silently showing fewer bars than assessments exist.
    const failed = gaps.filter((g) => g === null).length;
    if (failed) toast(`${failed} assessment(s) failed to load for this chart`, "error");
    const rows = state.assessments
      .map((a, i) => ({ a, gap: gaps[i] }))
      .filter((r) => r.gap);
    const names = rows.map((r) => `${r.a.name} (${r.a.framework_name})`);
    makeChart("chart-per-standard", {
      type: "bar",
      data: {
        labels: names,
        datasets: [{
          label: "Coverage %",
          data: rows.map((r) => r.gap.summary.coverage_pct),
          // Display banding for readability only — 70/40 are not thresholds any
          // standard defines; the coverage percentage itself is the honest figure.
          backgroundColor: rows.map((r) => {
            const pct = r.gap.summary.coverage_pct;
            return pct >= 70 ? "#2fbf71" : pct >= 40 ? "#f0a72e" : "#e5484d";
          }),
          borderRadius: 3,
        }],
      },
      options: {
        indexAxis: "y",
        scales: {
          x: { min: 0, max: 100 },
          // Assessment names can be long; truncate the axis, tooltip shows the full name.
          y: { ticks: { callback(value) { return shortLabel(this.getLabelForValue(value), 30); } } },
        },
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { title: (items) => (items.length ? names[items[0].dataIndex] : "") } },
        },
      },
    });
  } catch (err) {
    toast(err.message, "error");
  }
}

async function renderUnifiedMaturity() {
  try {
    const unified = await api("/api/maturity/unified");
    const themes = unified.themes.filter((t) => t.score !== null);
    $("#unified-empty").hidden = themes.length > 0;
    $("#unified-note").textContent = unified.note;
    if (!themes.length) return;
    makeChart("chart-unified-radar", {
      type: "radar",
      data: {
        labels: themes.map((t) => shortLabel(t.theme)), // tooltip title carries the full name
        datasets: [{
          label: "Unified maturity (all assessments)",
          data: themes.map((t) => t.score * 5),
          // Purple deliberately separates this heuristic cross-framework view from
          // the per-standard charts, which use status/band palette colors.
          borderColor: "#a78bfa",
          backgroundColor: "rgba(167,139,250,0.22)",
          pointBackgroundColor: "#a78bfa",
        }],
      },
      options: {
        scales: {
          r: {
            min: 0,
            max: 5,
            ticks: { stepSize: 1, backdropColor: "transparent", color: "#6b7690", font: { size: 10 } },
            grid: { color: "rgba(42,53,80,0.7)" },
            angleLines: { color: "rgba(42,53,80,0.7)" },
            pointLabels: { color: "#c3cde0", font: { size: 11, weight: 600 } },
          },
        },
        plugins: {
          legend: { position: "bottom", labels: { usePointStyle: true, boxWidth: 9, padding: 14 } },
          tooltip: { callbacks: { title: (items) => (items.length ? themes[items[0].dataIndex].theme : "") } },
        },
      },
    });
  } catch (err) {
    // Non-fatal: unified view simply stays empty.
  }
}

// ---------------------------------------------------------------------------
// Assessments tab
// ---------------------------------------------------------------------------

const STATUSES = ["implemented", "partial", "planned", "not_implemented", "not_applicable"];
// Gap statuses in severity order (mirrors the backend's GAP_STATUSES).
const GAP_STATUS_ORDER = ["not_implemented", "planned", "partial"];

function fillStatusSelect(select, includeBlank = false) {
  select.innerHTML = "";
  if (includeBlank) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "—";
    select.appendChild(opt);
  }
  for (const s of STATUSES) {
    const opt = document.createElement("option");
    opt.value = s;
    opt.textContent = statusLabel(s);
    select.appendChild(opt);
  }
}

// Populate a status filter dropdown. The current selection is preserved when
// it is still a valid option (e.g. across re-renders after saving states).
function fillStatusFilter(select, entries, allLabel) {
  const prev = select.value;
  select.innerHTML = "";
  const all = document.createElement("option");
  all.value = "";
  all.textContent = allLabel;
  select.appendChild(all);
  for (const [value, label] of entries) {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = label;
    select.appendChild(opt);
  }
  select.value = entries.some(([v]) => v === prev) ? prev : "";
}

// Show/hide table rows by their data-status and refresh the count hint.
// Rows without a data-status (e.g. the "no gaps" placeholder) are ignored.
function applyStatusFilter(tableSel, selectId, countId, noun) {
  const tbody = $(`${tableSel} tbody`);
  const rows = Array.from(tbody.querySelectorAll("tr")).filter((tr) => tr.dataset.status);
  const value = $(selectId).value;
  let shown = 0;
  for (const tr of rows) {
    const visible = !value || tr.dataset.status === value;
    tr.hidden = !visible;
    if (visible) shown += 1;
  }
  const emptyRow = tbody.querySelector(".filter-empty");
  if (shown === 0 && rows.length > 0) {
    let row = emptyRow;
    if (!row) {
      row = document.createElement("tr");
      row.className = "filter-empty";
      const td = cell(`No ${noun} match this filter.`);
      td.colSpan = $(`${tableSel} thead th`).length;
      row.appendChild(td);
      tbody.appendChild(row);
    }
    row.hidden = false;
  } else if (emptyRow) {
    emptyRow.remove();
  }
  $(countId).textContent = value ? `Showing ${shown} of ${rows.length} ${noun}` : `${rows.length} ${noun}`;
}

fillStatusSelect($("#add-state-status"));

$("#assessment-form").addEventListener("submit", (event) => {
  event.preventDefault();
  withBusy(submitButton(event), async () => {
    try {
      const created = await api("/api/assessments", {
        method: "POST",
        body: {
          name: $("#assess-name").value,
          framework: $("#assess-framework").value,
          notes: $("#assess-notes").value || null,
        },
      });
      $("#assess-name").value = "";
      $("#assess-notes").value = "";
      toast(`Created assessment "${created.name}"`);
      await loadAssessments();
      await openAssessment(created.id);
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

function renderAssessmentTable() {
  const tbody = $("#assessment-table tbody");
  tbody.innerHTML = "";
  if (!state.assessments.length) {
    const tr = document.createElement("tr");
    const td = cell("No assessments yet — create one above, or load the example states.");
    td.colSpan = 5;
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }
  for (const a of state.assessments) {
    const tr = document.createElement("tr");
    tr.classList.add("clickable");
    tr.addEventListener("click", () => openAssessment(a.id));
    tr.appendChild(cell(a.name));
    tr.appendChild(cell(a.framework_name));
    tr.appendChild(cell(a.declared));
    tr.appendChild(cell(evFormatTime(a.updated_at)));
    tbody.appendChild(tr);
  }
}

async function openAssessment(id) {
  state.currentAssessmentId = id;
  $("#dash-assessment-select").value = String(id);
  refreshDashboard();
  try {
    const assessment = await api(`/api/assessments/${id}`);
    renderAssessmentDetail(assessment);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function renderAssessmentDetail(assessment) {
  $("#assessment-detail").hidden = false;
  $("#summary-result").hidden = true;
  $("#detail-title").textContent = `${assessment.name} — ${assessment.framework_name}`;
  $("#btn-gap-report").href = `/api/assessments/${assessment.id}/gap/report.md`;
  $("#btn-load-example").style.display = assessment.framework === "iso27001" ? "" : "none";

  // Control picker for adding states.
  const controlSelect = $("#add-state-control");
  controlSelect.innerHTML = '<option value="">— choose a control —</option>';
  let titles = {};
  try {
    const controls = await api(`/api/frameworks/${assessment.framework}/controls`);
    for (const c of controls) {
      const opt = document.createElement("option");
      opt.value = c.id;
      opt.textContent = `${c.id} — ${c.title}`;
      controlSelect.appendChild(opt);
    }
    titles = Object.fromEntries(controls.map((c) => [c.id, c.title]));
  } catch (err) {
    toast(err.message, "error");
  }

  // States table.
  const tbody = $("#state-table tbody");
  tbody.innerHTML = "";
  for (const s of assessment.states) {
    const tr = document.createElement("tr");
    tr.dataset.status = s.status;
    tr.appendChild(cell(s.control_id));
    tr.appendChild(cell(titles[s.control_id] || s.control_id));

    const statusSelect = document.createElement("select");
    fillStatusSelect(statusSelect);
    statusSelect.value = s.status;
    statusSelect.dataset.controlId = s.control_id;
    statusSelect.className = "state-status";
    tr.appendChild(statusSelect);

    const evidenceArea = document.createElement("textarea");
    evidenceArea.rows = 1;
    evidenceArea.value = s.evidence || "";
    evidenceArea.placeholder = "Evidence note";
    evidenceArea.dataset.controlId = s.control_id;
    evidenceArea.className = "state-evidence";
    evidenceArea.addEventListener("input", () => autoGrow(evidenceArea));
    tr.appendChild(evidenceArea);

    // SoA justification: rationale for the apply/exclude decision (cl. 6.1.3(d)).
    // Distinct from evidence — evidence never enters the SoA document.
    const rationaleArea = document.createElement("textarea");
    rationaleArea.rows = 1;
    rationaleArea.value = s.rationale || "";
    rationaleArea.placeholder = "Justification (why applied/excluded)";
    rationaleArea.dataset.controlId = s.control_id;
    rationaleArea.className = "state-rationale";
    rationaleArea.addEventListener("input", () => autoGrow(rationaleArea));
    tr.appendChild(rationaleArea);

    const actionsTd = document.createElement("td");
    const delBtn = document.createElement("button");
    delBtn.className = "btn small danger";
    delBtn.textContent = "Remove";
    delBtn.addEventListener("click", async () => {
      if (!confirm(`Remove declared state for ${s.control_id}?`)) return;
      try {
        await api(`/api/assessments/${assessment.id}/states/${encodeURIComponent(s.control_id)}`, { method: "DELETE" });
        toast(`Removed ${s.control_id}`);
        await openAssessment(assessment.id);
        await loadAssessments();
      } catch (err) {
        toast(err.message, "error");
      }
    });
    actionsTd.appendChild(delBtn);
    tr.appendChild(actionsTd);
    tbody.appendChild(tr);
    autoGrow(evidenceArea);
    autoGrow(rationaleArea);
  }
  fillStatusFilter($("#state-filter"), STATUSES.map((s) => [s, statusLabel(s)]), "All statuses");
  $("#state-filter-row").hidden = !assessment.states.length;
  applyStatusFilter("#state-table", "#state-filter", "#state-filter-count", "states");

  // Gap summary + gap table.
  try {
    const gap = await api(`/api/assessments/${assessment.id}/gap`);
    const kpis = $("#detail-kpis");
    kpis.innerHTML = "";
    // Coverage is a derived share of declared controls — undecided controls are
    // excluded until assessed, so it gets no verdict coloring; the caption below
    // the KPI row (and the tooltip) carries its denominator (docs/specs/ui-honesty-captions.md §3).
    const coverageCaption = "Coverage is the weighted share of declared controls — undecided controls are excluded until assessed.";
    const items = [
      { label: "Declared", value: gap.summary.declared, cls: "" },
      { label: "Unassessed", value: gap.summary.unassessed, cls: "amber" },
      { label: "Coverage", value: `${gap.summary.coverage_pct}%`, cls: "", title: coverageCaption },
      { label: "Gaps", value: gap.summary.gap_count, cls: gap.summary.gap_count ? "red" : "green" },
    ];
    for (const item of items) {
      const div = document.createElement("div");
      div.className = `kpi ${item.cls}`;
      if (item.title) div.title = item.title;
      div.innerHTML = `<div class="value"></div><div class="label"></div>`;
      $(".value", div).textContent = item.value;
      $(".label", div).textContent = item.label;
      kpis.appendChild(div);
    }
    $("#detail-kpi-caption").textContent = coverageCaption;

    const gapBody = $("#gap-table tbody");
    gapBody.innerHTML = "";
    if (!gap.gaps.length) {
      const tr = document.createElement("tr");
      const td = cell("No gaps among declared controls.");
      td.colSpan = 5;
      tr.appendChild(td);
      gapBody.appendChild(tr);
    }
    for (const g of gap.gaps) {
      const tr = document.createElement("tr");
      tr.dataset.status = g.status;
      tr.appendChild(cell(g.id));
      tr.appendChild(cell(g.title));
      tr.appendChild(cell(g.group));
      const statusTd = document.createElement("td");
      statusTd.appendChild(statusBadge(g.status));
      tr.appendChild(statusTd);
      tr.appendChild(cell(g.evidence));
      gapBody.appendChild(tr);
    }
    const presentGapStatuses = [...new Set(gap.gaps.map((g) => g.status))]
      .sort((a, b) => GAP_STATUS_ORDER.indexOf(a) - GAP_STATUS_ORDER.indexOf(b));
    fillStatusFilter($("#gap-filter"), presentGapStatuses.map((s) => [s, statusLabel(s)]), "All gaps");
    $("#gap-filter-row").hidden = !gap.gaps.length;
    applyStatusFilter("#gap-table", "#gap-filter", "#gap-filter-count", "gaps");
  } catch (err) {
    toast(err.message, "error");
  }

  // Statement of Applicability (ISO/IEC 27001 only — API rejects others honestly).
  await renderSoa(assessment);

  // Coverage ripple: verified relationships only (see /api/.../mapping).
  await renderMapping(assessment);

  // Curated cross-framework crosswalk (see /api/.../crosswalk).
  await renderCrosswalk(assessment);

  // Derived provisional postures on verified pairs (see /api/.../derive).
  await renderDerived(assessment);
}

// Verified coverage ripple: standard cross-references + structural parent links.
async function renderMapping(assessment) {
  const hint = $("#mapping-hint");
  const wrap = $("#mapping-links");
  wrap.innerHTML = "";
  let data;
  try {
    data = await api(`/api/assessments/${assessment.id}/mapping`);
  } catch (err) {
    hint.textContent = err.message;
    return;
  }

  const s = data.summary;
  if (!assessment.states.length) {
    hint.textContent = "Declare control states to see verified coverage relationships.";
    return;
  }
  if (!s.declared_with_links) {
    hint.textContent =
      "This standard does not declare cross-references between its own controls, " +
      "so no verified ripple applies. For review candidates, use the heuristic " +
      "mapping tool on the Frameworks tab.";
    return;
  }
  hint.textContent =
    `${s.declared_with_links} of ${assessment.states.length} declared control(s) have verified relationships ` +
    `(${s.total_links} link${s.total_links === 1 ? "" : "s"}; ${s.undeclared_related} related control(s) not yet declared). ` +
    "Links come from the standard itself or catalog structure — never inferred from matching IDs.";

  for (const entry of data.links) {
    const card = document.createElement("div");
    card.className = "ripple-card";

    const head = document.createElement("div");
    head.className = "ripple-head";
    const idEl = document.createElement("strong");
    idEl.textContent = entry.control.id;
    head.appendChild(idEl);
    head.appendChild(document.createTextNode(` — ${entry.control.title}`));
    head.appendChild(statusBadge(entry.control.status));
    card.appendChild(head);

    for (const r of entry.related) {
      const row = document.createElement("div");
      row.className = "ripple-link";

      const top = document.createElement("div");
      top.className = "ripple-link-top";
      if (r.status) {
        top.appendChild(statusBadge(r.status));
      } else {
        top.appendChild(badge("not declared", "none"));
      }
      if (r.framework !== data.framework) {
        const fw = document.createElement("span");
        fw.className = "ripple-fw";
        fw.textContent = r.framework_name || r.framework;
        top.appendChild(fw);
      }
      const rid = document.createElement("strong");
      rid.textContent = r.id;
      top.appendChild(rid);
      top.appendChild(document.createTextNode(` — ${r.title}`));
      top.appendChild(badge(data.basis_labels[r.basis] || r.basis, "basis"));
      row.appendChild(top);

      const note = document.createElement("div");
      note.className = "ripple-note";
      note.textContent = r.note;
      row.appendChild(note);

      card.appendChild(row);
    }
    wrap.appendChild(card);
  }
}

// Curated cross-framework crosswalk: hand-verified pairings from crosswalks/.
async function renderCrosswalk(assessment) {
  const hint = $("#crosswalk-hint");
  const wrap = $("#crosswalk-matches");
  wrap.innerHTML = "";
  let data;
  try {
    data = await api(`/api/assessments/${assessment.id}/crosswalk`);
  } catch (err) {
    hint.textContent = err.message;
    return;
  }

  const s = data.summary;
  if (!assessment.states.length) {
    hint.textContent = "Declare control states to see curated cross-framework mappings.";
    return;
  }
  if (!s.declared_with_matches) {
    const pairs = data.available_pairs || [];
    if (pairs.length) {
      hint.textContent =
        "None of your declared controls have a curated mapping in the published " +
        "crosswalk(s) yet. Available pairings: " +
        pairs.map((p) => `${p[0]} \u2194 ${p[1]}`).join(", ") + ".";
    } else {
      hint.textContent =
        "No curated crosswalk has been published for this framework yet. Mappings are " +
        "hand-verified pairings only — never inferred from matching IDs.";
    }
    return;
  }

  hint.textContent =
    `${s.declared_with_matches} of ${assessment.states.length} declared control(s) have curated mappings ` +
    `(${s.total_links} link${s.total_links === 1 ? "" : "s"}: ${s.verified_links} verified, ${s.candidate_links} candidate). ` +
    "Candidate links are proposed pairings pending SME review — check the cited references before relying on them.";

  for (const entry of data.matches) {
    const card = document.createElement("div");
    card.className = "ripple-card";

    const head = document.createElement("div");
    head.className = "ripple-head";
    const idEl = document.createElement("strong");
    idEl.textContent = entry.control.id;
    head.appendChild(idEl);
    head.appendChild(document.createTextNode(` — ${entry.control.title}`));
    head.appendChild(statusBadge(entry.control.status));
    card.appendChild(head);

    for (const l of entry.links) {
      const row = document.createElement("div");
      row.className = "ripple-link";

      const top = document.createElement("div");
      top.className = "ripple-link-top";
      // Direction wording: declared control as source -> it also addresses the
      // counterpart; declared control as target -> the counterpart is addressed by it.
      const dir = document.createElement("span");
      dir.className = "ripple-fw";
      dir.textContent = l.direction === "outbound" ? "also addresses" : "addressed by";
      top.appendChild(dir);

      const fw = document.createElement("span");
      fw.className = "ripple-fw";
      fw.textContent = l.framework_name || l.framework;
      top.appendChild(fw);

      const rid = document.createElement("strong");
      rid.textContent = l.id;
      top.appendChild(rid);
      top.appendChild(document.createTextNode(` — ${l.title}`));

      top.appendChild(badge(data.relationship_labels[l.relationship] || l.relationship, "basis"));
      top.appendChild(badge(l.verification, l.verification === "verified" ? "verified" : "candidate"));
      row.appendChild(top);

      const note = document.createElement("div");
      note.className = "ripple-note";
      note.textContent = l.rationale;
      row.appendChild(note);

      if (l.verified_against && l.verified_against.length) {
        const refs = document.createElement("div");
        refs.className = "crosswalk-refs";
        refs.textContent = "Checked against: " + l.verified_against.join(" · ");
        row.appendChild(refs);
      }

      card.appendChild(row);
    }
    wrap.appendChild(card);
  }
}

// Derived provisional postures: assess-once on verified crosswalk pairs.
async function renderDerived(assessment) {
  const hint = $("#derive-hint");
  const wrap = $("#derive-results");
  wrap.innerHTML = "";
  let data;
  try {
    data = await api(`/api/assessments/${assessment.id}/derive`);
  } catch (err) {
    hint.textContent = err.message;
    return;
  }

  const s = data.summary;
  if (!assessment.states.length) {
    hint.textContent = "Declare control states to derive provisional postures for paired frameworks.";
    return;
  }
  if (!data.derivations.length) {
    const pairs = data.available_pairs || [];
    if (pairs.length) {
      hint.textContent =
        "None of your declared controls have a verified crosswalk mapping yet. Verified pairs: " +
        pairs.map((p) => `${p[0]} \u2194 ${p[1]}`).join(", ") + ". Candidate pairings are never used for derivation.";
    } else {
      hint.textContent =
        "No curated crosswalk has been published for this framework yet. Derivation uses hand-verified " +
        "pairings only — never inferred from matching IDs.";
    }
    return;
  }

  hint.textContent =
    `${s.declared_controls_with_verified_mapping} declared control(s) carry verified mappings ` +
    `(${s.verified_entries_used} verified entr${s.verified_entries_used === 1 ? "y" : "ies"} used, ` +
    `${s.candidate_entries_ignored} candidate ignored). ${data.disclaimer}`;

  for (const d of data.derivations) {
    const card = document.createElement("div");
    card.className = "ripple-card";

    const head = document.createElement("div");
    head.className = "ripple-head";
    const fwEl = document.createElement("strong");
    fwEl.textContent = `${d.derived_framework_name} — derived posture`;
    head.appendChild(fwEl);
    head.appendChild(badge(d.direction === "outbound" ? "assessed as source" : "assessed as target", "basis"));
    const scope = d.mapped_scope;
    head.appendChild(
      badge(`mapped scope ${scope.derived}/${scope.target_total}`, "verified")
    );
    card.appendChild(head);

    const note = document.createElement("div");
    note.className = "ripple-note";
    note.textContent =
      `${scope.no_mapped_evidence} target control(s) have no mapped evidence and are excluded from the ` +
      `rollup — not counted as gaps.`;
    card.appendChild(note);

    for (const row of d.derived_states) {
      const item = document.createElement("div");
      item.className = "ripple-link";

      const top = document.createElement("div");
      top.className = "ripple-link-top";
      const rid = document.createElement("strong");
      rid.textContent = row.id;
      top.appendChild(rid);
      top.appendChild(document.createTextNode(` — ${row.title}`));
      top.appendChild(statusBadge(row.status));
      top.appendChild(badge(`${row.credit} credit`, row.credit === "full" ? "verified" : "candidate"));
      item.appendChild(top);

      const why = document.createElement("div");
      why.className = "ripple-note";
      why.textContent = row.evidence;
      item.appendChild(why);

      if (row.provenance.length > 1) {
        const others = row.provenance.slice(1)
          .map((p) => `${p.control_id} (${p.relationship_label}, declared ${statusLabel(p.declared_status)})`)
          .join(" · ");
        const prov = document.createElement("div");
        prov.className = "crosswalk-refs";
        prov.textContent = "Also mapped via: " + others;
        item.appendChild(prov);
      }

      card.appendChild(item);
    }

    // Rollup over the mapped scope only.
    const rollup = document.createElement("div");
    rollup.className = "ripple-link";
    const m = d.rollup.maturity;
    const stats = document.createElement("div");
    stats.className = "ripple-note";
    stats.textContent =
      `Mapped-scope coverage ${d.rollup.summary.coverage_pct}% over ${d.rollup.summary.assessable} derived control(s); ` +
      `provisional maturity level ${m.level}${m.score === null ? "" : ` (${m.score})`}.`;
    rollup.appendChild(stats);
    card.appendChild(rollup);

    wrap.appendChild(card);
  }
}

// Statement of Applicability panel (spec: docs/specs/soa-generator.md §9).
// ISO/IEC 27001 only: the API answers 400 for other frameworks and we surface
// that message as an honest note — never fabricate an SoA for another standard.
const SOA_APPLIED_LABELS = { yes: "Yes", no: "No", pending: "Pending" };

async function renderSoa(assessment) {
  const note = $("#soa-note");
  const panel = $("#soa-panel");
  panel.hidden = true;
  try {
    const doc = await api(`/api/assessments/${assessment.id}/soa`);
    note.hidden = true;
    panel.hidden = false;

    $("#soa-badge").textContent = doc.framework_name;
    $("#soa-disclaimer").textContent = doc.disclaimer;
    $("#soa-dl-csv").href = `/api/assessments/${assessment.id}/soa.csv`;
    $("#soa-dl-pdf").href = `/api/assessments/${assessment.id}/soa.pdf`;
    $("#soa-dl-docx").href = `/api/assessments/${assessment.id}/soa.docx`;

    const kpis = $("#soa-kpis");
    kpis.innerHTML = "";
    const s = doc.summary;
    const items = [
      { label: "Controls", value: s.total_controls, cls: "" },
      { label: "Applied", value: s.applied, cls: "green" },
      { label: "Excluded", value: s.excluded, cls: "" },
      { label: "Pending decision", value: s.pending_decision, cls: s.pending_decision ? "amber" : "" },
      { label: "Justification missing", value: s.justification_missing, cls: s.justification_missing ? "amber" : "green" },
    ];
    for (const item of items) {
      const div = document.createElement("div");
      div.className = `kpi ${item.cls}`;
      div.innerHTML = `<div class="value"></div><div class="label"></div>`;
      $(".value", div).textContent = item.value;
      $(".label", div).textContent = item.label;
      kpis.appendChild(div);
    }

    const scopeEl = $("#soa-scope");
    if (doc.scope_note) {
      scopeEl.textContent = `Scope: ${doc.scope_note.detail}`;
      scopeEl.hidden = false;
    } else {
      scopeEl.hidden = true;
    }

    const tbody = $("#soa-preview tbody");
    tbody.innerHTML = "";
    for (const row of doc.rows) {
      const tr = document.createElement("tr");
      tr.appendChild(cell(row.control_id));
      tr.appendChild(cell(row.title));
      const appliedTd = document.createElement("td");
      appliedTd.appendChild(badge(SOA_APPLIED_LABELS[row.applied] || row.applied, row.applied));
      tr.appendChild(appliedTd);
      const implTd = document.createElement("td");
      if (row.implementation_status) {
        // "not implemented" (spaced label) maps back to the status vocabulary.
        const key = row.implementation_status === "not implemented" ? "not_implemented" : row.implementation_status;
        implTd.appendChild(statusBadge(key));
      } else {
        implTd.textContent = "—";
      }
      tr.appendChild(implTd);
      tr.appendChild(cell(row.justification || ""));
      tbody.appendChild(tr);
    }
  } catch (err) {
    // Non-ISO framework: show the API's own explanation, render nothing else.
    note.textContent = err.message;
    note.hidden = false;
  }
}

// Save all edited rows in one bulk PUT.
$("#state-table").addEventListener("change", () => { /* handled on explicit save below */ });

// Status filters (client-side row hiding; saved-state vocabulary only).
$("#state-filter").addEventListener("change", () => {
  applyStatusFilter("#state-table", "#state-filter", "#state-filter-count", "states");
});
$("#gap-filter").addEventListener("change", () => {
  applyStatusFilter("#gap-table", "#gap-filter", "#gap-filter-count", "gaps");
});

async function saveStates(assessmentId) {
  const items = [];
  $$("#state-table .state-status").forEach((select) => {
    const controlId = select.dataset.controlId;
    const evidence = $(`#state-table .state-evidence[data-control-id="${CSS.escape(controlId)}"]`);
    const rationale = $(`#state-table .state-rationale[data-control-id="${CSS.escape(controlId)}"]`);
    items.push({
      control_id: controlId,
      status: select.value,
      evidence: evidence ? evidence.value || null : null,
      rationale: rationale ? rationale.value.trim() || null : null,
    });
  });
  if (!items.length) return;
  try {
    await api(`/api/assessments/${assessmentId}/states`, { method: "PUT", body: items });
    toast(`Saved ${items.length} control state(s)`);
    await openAssessment(assessmentId);
    await loadAssessments();
    renderDashboardKpis();
  } catch (err) {
    toast(err.message, "error");
  }
}

// Add a save button dynamically under the state table (kept in HTML-free flow).
(function addSaveButton() {
  const form = $("#add-state-form");
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn primary";
  btn.textContent = "Save all edits";
  btn.addEventListener("click", (event) => {
    // Bulk PUT is an upsert, but the guard still avoids a redundant double-save.
    if (state.currentAssessmentId) withBusy(event.currentTarget, () => saveStates(state.currentAssessmentId));
  });
  form.appendChild(btn);
})();

$("#add-state-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!state.currentAssessmentId) return;
  const controlId = $("#add-state-control").value;
  if (!controlId) { toast("Choose a control first", "error"); return; }
  withBusy(submitButton(event), async () => {
    try {
      await api(`/api/assessments/${state.currentAssessmentId}/states`, {
        method: "PUT",
        body: [{
          control_id: controlId,
          status: $("#add-state-status").value,
          evidence: $("#add-state-evidence").value || null,
          rationale: $("#add-state-rationale").value.trim() || null,
        }],
      });
      $("#add-state-control").value = "";
      $("#add-state-evidence").value = "";
      $("#add-state-rationale").value = "";
      toast(`Declared ${controlId}`);
      await openAssessment(state.currentAssessmentId);
      await loadAssessments();
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

$("#btn-load-example").addEventListener("click", async () => {
  if (!state.currentAssessmentId) return;
  try {
    const example = await api("/api/example/states");
    const items = Object.entries(example.states).map(([control_id, v]) => ({
      control_id,
      status: typeof v === "string" ? v : v.status,
      evidence: typeof v === "string" ? null : (v.evidence || null),
      rationale: typeof v === "string" ? null : (v.rationale || null),
    }));
    await api(`/api/assessments/${state.currentAssessmentId}/states`, { method: "PUT", body: items });
    toast(`Loaded ${items.length} example states`);
    await openAssessment(state.currentAssessmentId);
    await loadAssessments();
  } catch (err) {
    toast(err.message, "error");
  }
});

$("#btn-delete-assessment").addEventListener("click", async () => {
  if (!state.currentAssessmentId) return;
  if (!confirm("Delete this assessment and all its declared states?")) return;
  try {
    await api(`/api/assessments/${state.currentAssessmentId}`, { method: "DELETE" });
    state.currentAssessmentId = null;
    $("#assessment-detail").hidden = true;
    toast("Assessment deleted");
    await loadAssessments();
    renderDashboardKpis();
    refreshDashboard();
  } catch (err) {
    toast(err.message, "error");
  }
});

// ---------------------------------------------------------------------------
// Frameworks tab
// ---------------------------------------------------------------------------

// Simple English pluralisation for unit nouns (subcategory -> subcategories).
function pluralize(word) {
  if (/[^aeiou]y$/.test(word)) return word.slice(0, -1) + "ies";
  return word + "s";
}

function renderFrameworkCards() {
  const grid = $("#framework-cards");
  grid.innerHTML = "";
  for (const fw of state.frameworks) {
    const card = document.createElement("div");
    card.className = "fw-card";
    card.innerHTML = `
      <h3></h3>
      <p class="meta fw-version"></p>
      <p class="meta fw-publisher"></p>
      <p class="meta fw-license"></p>
      <p class="meta fw-verified"></p>`;
    $("h3", card).textContent = fw.name;
    $(".fw-version", card).textContent = `${fw.control_count} ${pluralize(fw.unit)} · v${fw.version}`;
    $(".fw-publisher", card).textContent = fw.publisher;
    $(".fw-license", card).textContent = `License: ${fw.license}`;
    $(".fw-verified", card).textContent = `Verified: ${fw.verified_date}`;
    grid.appendChild(card);
  }
}

async function browseControls() {
  const framework = $("#browse-framework").value;
  if (!framework) return;
  const params = new URLSearchParams();
  if ($("#browse-search").value.trim()) params.set("q", $("#browse-search").value.trim());
  if ($("#browse-group").value) params.set("group", $("#browse-group").value);
  try {
    const controls = await api(`/api/frameworks/${framework}/controls?${params}`);
    const tbody = $("#browse-table tbody");
    tbody.innerHTML = "";
    for (const c of controls) {
      const tr = document.createElement("tr");
      tr.appendChild(cell(c.id));
      tr.appendChild(cell(c.title));
      tr.appendChild(cell(c.group));
      const stmtTd = cell(c.statement);
      stmtTd.style.color = "var(--muted)";
      tr.appendChild(stmtTd);
      tbody.appendChild(tr);
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

$("#browse-framework").addEventListener("change", async () => {
  // Rebuild the group filter for the chosen framework.
  const groupSelect = $("#browse-group");
  groupSelect.innerHTML = '<option value="">All domains</option>';
  try {
    const controls = await api(`/api/frameworks/${$("#browse-framework").value}/controls`);
    const groups = [...new Set(controls.map((c) => c.group).filter(Boolean))].sort();
    for (const g of groups) {
      const opt = document.createElement("option");
      opt.value = g;
      opt.textContent = g;
      groupSelect.appendChild(opt);
    }
  } catch { /* ignore */ }
  await browseControls();
});

$("#browse-group").addEventListener("change", browseControls);

let searchTimer = null;
$("#browse-search").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(browseControls, 300);
});

// Mapping tool: control options follow the selected framework.
async function fillMapControls() {
  const framework = $("#map-framework").value;
  const select = $("#map-control");
  select.innerHTML = '<option value="">— choose a control —</option>';
  if (!framework) return;
  try {
    const controls = await api(`/api/frameworks/${framework}/controls`);
    for (const c of controls) {
      const opt = document.createElement("option");
      opt.value = c.id;
      opt.textContent = `${c.id} — ${c.title}`;
      select.appendChild(opt);
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

$("#map-framework").addEventListener("change", fillMapControls);

$("#map-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const framework = $("#map-framework").value;
  const controlId = $("#map-control").value;
  if (!controlId) { toast("Choose a control first", "error"); return; }
  try {
    const result = await api(`/api/map?framework=${encodeURIComponent(framework)}&control_id=${encodeURIComponent(controlId)}`);
    const table = $("#map-table");
    table.hidden = false;
    const tbody = $("tbody", table);
    tbody.innerHTML = "";
    if (!result.suggestions.length) {
      const tr = document.createElement("tr");
      const td = cell("No token-overlap suggestions found.");
      td.colSpan = 4;
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }
    for (const s of result.suggestions) {
      const fwName = state.frameworks.find((f) => f.key === s.framework)?.name || s.framework;
      const tr = document.createElement("tr");
      tr.appendChild(cell(fwName));
      tr.appendChild(cell(s.id));
      tr.appendChild(cell(s.title));
      tr.appendChild(cell(s.score.toFixed(3)));
      tbody.appendChild(tr);
    }
  } catch (err) {
    toast(err.message, "error");
  }
});

// ---------------------------------------------------------------------------
// Risk register tab
// ---------------------------------------------------------------------------

function fillScaleSelect(select, includeBlank = false) {
  for (let v = 1; v <= 5; v++) {
    const opt = document.createElement("option");
    opt.value = String(v);
    opt.textContent = String(v);
    select.appendChild(opt);
  }
}
fillScaleSelect($("#risk-ih"));
fillScaleSelect($("#risk-iim"));
fillScaleSelect($("#risk-rl"), true);
fillScaleSelect($("#risk-rim"), true);

$("#risk-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const body = {
    title: $("#risk-title").value,
    description: $("#risk-desc").value || null,
    inherent_likelihood: Number($("#risk-ih").value),
    inherent_impact: Number($("#risk-iim").value),
    residual_likelihood: $("#risk-rl").value ? Number($("#risk-rl").value) : null,
    residual_impact: $("#risk-rim").value ? Number($("#risk-rim").value) : null,
    owner: $("#risk-owner").value || null,
    status: $("#risk-status").value,
    assessment_id: $("#risk-assessment").value ? Number($("#risk-assessment").value) : null,
    control_id: riskControlLink,
    treatment: $("#risk-treatment").value || null,
    treatment_rationale: $("#risk-treatment-rationale").value || null,
  };
  withBusy(submitButton(event), async () => {
    try {
      const created = await api("/api/risks", { method: "POST", body });
      $("#risk-form").reset();
      riskControlLink = null;
      renderControlChip();
      toast("Risk added");
      await loadRisks();
      // Suggestion only (spec: docs/specs/treatment-link.md §4): a mitigate
      // decision offers to prefill the action form. Nothing persists until the
      // user submits that form explicitly.
      if (body.treatment === "mitigate") {
        showMitigateSuggestion(created);
      }
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

// Control linkage for the risk form: set only via "Add to register" from a
// derived candidate (spec §8). The chip is removable before submit; the API
// rejects control_id without assessment_id, so both travel together.
let riskControlLink = null;

function renderControlChip() {
  const row = $("#risk-control-chip");
  row.innerHTML = "";
  if (!riskControlLink) return;
  const chip = document.createElement("button");
  chip.type = "button";
  chip.className = "chip";
  chip.textContent = `Linked control: ${riskControlLink} ✕`;
  chip.title = "Remove the assessment linkage";
  chip.addEventListener("click", () => {
    riskControlLink = null;
    renderControlChip();
  });
  row.appendChild(chip);
}

function fillRiskSelects() {
  for (const select of [$("#risk-assessment"), $("#candidate-assessment"), $("#export-assessment"), $("#action-export-assessment")]) {
    const placeholder = select.querySelector("option"); // keep the "— … —" option
    select.innerHTML = "";
    if (placeholder) select.appendChild(placeholder);
    for (const a of state.assessments) {
      const opt = document.createElement("option");
      opt.value = String(a.id);
      opt.textContent = `${a.name} — ${a.framework_name}`;
      select.appendChild(opt);
    }
  }
  refreshRiskExportLinks();
}

// Risk-register export (spec: docs/specs/risk-export.md §8). The download
// links are static endpoints; only the assessment filter changes their hrefs.
function refreshRiskExportLinks() {
  const id = $("#export-assessment").value;
  const query = id ? `?assessment_id=${id}` : "";
  $("#risk-dl-csv").href = `/api/risk-export.csv${query}`;
  $("#risk-dl-pdf").href = `/api/risk-export.pdf${query}`;
  $("#risk-dl-docx").href = `/api/risk-export.docx${query}`;
}

$("#export-assessment").addEventListener("change", refreshRiskExportLinks);

// ---------------------------------------------------------------------------
// Risk candidates from gaps (spec §8): preview only, never auto-persisted.
// ---------------------------------------------------------------------------

$("#derive-candidates").addEventListener("click", async () => {
  const select = $("#candidate-assessment");
  if (!select.value) {
    toast("Pick an assessment first", "error");
    return;
  }
  try {
    renderCandidates(await api(`/api/assessments/${select.value}/risk-candidates`));
  } catch (err) {
    toast(err.message, "error");
  }
});

function renderCandidates(payload) {
  $("#candidate-note").textContent = payload.note;
  const table = $("#candidate-table");
  const tbody = table.querySelector("tbody");
  tbody.innerHTML = "";
  if (!payload.candidates.length) {
    const tr = document.createElement("tr");
    const td = cell("No gaps in this assessment — nothing to derive.");
    td.colSpan = 5;
    tr.appendChild(td);
    tbody.appendChild(tr);
    table.hidden = false;
    return;
  }
  for (const candidate of payload.candidates) {
    const tr = document.createElement("tr");
    tr.appendChild(cell(candidate.control_id));
    tr.appendChild(cell(candidate.title));
    const statusTd = document.createElement("td");
    statusTd.appendChild(statusBadge(candidate.gap_status));
    tr.appendChild(statusTd);
    tr.appendChild(cell(candidate.group));
    const actionsTd = document.createElement("td");
    const addBtn = document.createElement("button");
    addBtn.className = "btn small";
    addBtn.textContent = "Add to register";
    addBtn.addEventListener("click", () => prefillFromCandidate(payload, candidate));
    actionsTd.appendChild(addBtn);
    tr.appendChild(actionsTd);
    tbody.appendChild(tr);
  }
  table.hidden = false;
}

function prefillFromCandidate(payload, candidate) {
  $("#risk-title").value = candidate.title;
  $("#risk-desc").value = candidate.description;
  $("#risk-assessment").value = String(payload.assessment_id);
  riskControlLink = candidate.control_id;
  renderControlChip();
  // Scale selects are deliberately untouched: candidates carry no scores, and
  // scoring + treatment remain human acts (spec §5 honesty rules).
  $("#risk-form").scrollIntoView({ behavior: "smooth", block: "start" });
  toast("Candidate copied into the form — score it and decide the treatment yourself.");
}

async function loadRisks() {
  let risks = [];
  try {
    risks = await api("/api/risks");
  } catch (err) {
    toast(err.message, "error");
    return;
  }
  loadRiskSummary(); // independent fetch; a failure just leaves the hint blank
  riskRegisterCache = risks; // feeds the corrective-actions risk select (§9)
  fillActionRiskSelect();
  // §3: a reload invalidates any drill-down coordinate — scores may have changed
  // under it, so a stale cell must never silently hide rows.
  heatmapFilter = null;
  applyHeatmapFilter();

  const tbody = $("#risk-table tbody");
  tbody.innerHTML = "";
  if (!risks.length) {
    const tr = document.createElement("tr");
    const td = cell("No risks registered yet.");
    td.colSpan = 8;
    tr.appendChild(td);
    tbody.appendChild(tr);
    renderHeatmap([]);
    await loadActions(); // no risks → no actions possible (FK), but keep the panel honest
    return;
  }
  for (const r of risks) {
    const tr = document.createElement("tr");
    // Drill-down coordinates (spec: docs/specs/risk-heatmap.md §3). Both views'
    // positions are stored so switching view mode never needs a re-fetch; the
    // residual attributes stay empty when unscored — such a row is simply not
    // matchable in residual view, which is the honest state.
    tr.dataset.inherentL = String(r.inherent.likelihood);
    tr.dataset.inherentI = String(r.inherent.impact);
    tr.dataset.residualL = r.residual ? String(r.residual.likelihood) : "";
    tr.dataset.residualI = r.residual ? String(r.residual.impact) : "";
    tr.appendChild(cell(r.title));

    const inherentTd = document.createElement("td");
    const inherentBand = String(r.inherent.band).toLowerCase();
    inherentTd.appendChild(badge(`${r.inherent.likelihood}×${r.inherent.impact} = ${r.inherent.score} ${r.inherent.band}`, inherentBand));
    tr.appendChild(inherentTd);

    const residualTd = document.createElement("td");
    if (r.residual) {
      const residualBand = String(r.residual.band).toLowerCase();
      residualTd.appendChild(badge(`${r.residual.likelihood}×${r.residual.impact} = ${r.residual.score} ${r.residual.band}`, residualBand));
      if (r.comparison) {
        const note = document.createElement("div");
        note.className = "hint";
        const delta = r.comparison.score_delta;
        const move = r.comparison.band_move;
        let verdict = "no band change";
        if (move < 0) verdict = `improved by ${-move} band(s)`;
        else if (move > 0) verdict = `worsened by ${move} band(s)`;
        note.textContent = `${verdict} · score delta ${delta > 0 ? "+" : ""}${delta}`;
        residualTd.appendChild(note);
      }
    } else {
      residualTd.textContent = "—";
      // Half-set residuals (sync-shaped rows) carry a data_warning from the API;
      // surface it instead of showing a bare dash that looks like plain unscored.
      if (r.data_warning) {
        const note = document.createElement("div");
        note.className = "hint";
        note.textContent = r.data_warning;
        residualTd.appendChild(note);
      }
    }
    tr.appendChild(residualTd);

    const treatmentTd = document.createElement("td");
    if (r.treatment) {
      treatmentTd.appendChild(badge(r.treatment, r.treatment));
    } else {
      // Undecided is surfaced, never hidden — dashed badge marks it as pending.
      treatmentTd.appendChild(badge("undecided", "undecided"));
    }
    tr.appendChild(treatmentTd);

    tr.appendChild(cell(r.owner));

    const statusTd = document.createElement("td");
    statusTd.textContent = riskStatusLabel(r.status);
    tr.appendChild(statusTd);

    const sourceTd = document.createElement("td");
    if (r.assessment_id != null) {
      sourceTd.textContent = r.control_id
        ? `assessment #${r.assessment_id} · ${r.control_id}`
        : `assessment #${r.assessment_id}`;
    } else {
      sourceTd.textContent = "—";
    }
    tr.appendChild(sourceTd);

    const actionsTd = document.createElement("td");
    const delBtn = document.createElement("button");
    delBtn.className = "btn small danger";
    delBtn.textContent = "Delete";
    delBtn.addEventListener("click", async () => {
      if (!confirm(`Delete risk "${r.title}"?`)) return;
      try {
        await api(`/api/risks/${r.id}`, { method: "DELETE" });
        toast("Risk deleted");
        await loadRisks();
      } catch (err) {
        toast(err.message, "error");
      }
    });
    actionsTd.appendChild(delBtn);
    tr.appendChild(actionsTd);
    tbody.appendChild(tr);
  }
  renderHeatmap(risks);
  await loadActions(); // after the register loads, so the action select is populated
}

// ---------------------------------------------------------------------------
// Heatmap view state (spec: docs/specs/risk-heatmap.md §2–§4). Both the view
// mode and the drill-down filter are transient UI state — never persisted,
// reset on reload. Band thresholds come from /api/risk-summary so cell colours,
// legend ranges and the register hint all match the server's banding; the
// built-in values are the previous hardcoded defaults (degrade to today's).
// ---------------------------------------------------------------------------

let heatmapView = "inherent"; // "inherent" | "residual"
let heatmapFilter = null;     // {likelihood, impact} or null — active drill-down cell
let bandThresholds = { low: 6, medium: 12, high: 19 };

function bandForScore(score) {
  return score <= bandThresholds.low ? "low"
    : score <= bandThresholds.medium ? "medium"
    : score <= bandThresholds.high ? "high"
    : "critical";
}

// Push server thresholds into every threshold-dependent display (§4). Called
// from loadRiskSummary; the HTML defaults already show the built-in values.
function updateBandDisplays(t) {
  bandThresholds = t;
  $("#risk-bands-hint").textContent =
    `bands: low ≤${t.low} · medium ≤${t.medium} · high ≤${t.high} · critical ≥${t.high + 1} (inherent)`;
  $("#hm-range-low").textContent = `Low 1–${t.low}`;
  $("#hm-range-medium").textContent = `Medium ${t.low + 1}–${t.medium}`;
  $("#hm-range-high").textContent = `High ${t.medium + 1}–${t.high}`;
  $("#hm-range-critical").textContent = `Critical ${t.high + 1}–25`;
  // Cell colours read the same cache — re-render immediately so they never lag
  // the legend/hint when server thresholds differ from the built-in defaults (§4).
  if (riskRegisterCache.length) renderHeatmap(riskRegisterCache);
}

function renderHeatmap(risks) {
  const grid = $("#heatmap");
  grid.innerHTML = "";
  // Counts by plotted likelihood (rows, 5→1) x impact (cols, 1→5) for the
  // current view. Residual mode counts only risks carrying a full residual
  // score; unscored risks are stated in the note, never placed (§2 honesty).
  const counts = Array.from({ length: 5 }, () => Array(5).fill(0));
  let unscored = 0;
  for (const r of risks) {
    if (heatmapView === "residual") {
      if (!r.residual) { unscored += 1; continue; }
      counts[r.residual.likelihood - 1][r.residual.impact - 1] += 1;
    } else {
      counts[r.inherent.likelihood - 1][r.inherent.impact - 1] += 1;
    }
  }
  const note = $("#heatmap-note");
  if (heatmapView === "residual" && unscored > 0) {
    note.textContent = `${unscored} of ${risks.length} risks have no residual score yet — not plotted in this view.`;
    note.hidden = false;
  } else {
    note.textContent = "";
    note.hidden = true;
  }

  grid.appendChild(document.createElement("div")); // corner
  for (let impact = 1; impact <= 5; impact++) {
    const label = document.createElement("div");
    label.className = "col-label";
    label.textContent = `I${impact}`;
    grid.appendChild(label);
  }
  for (let likelihood = 5; likelihood >= 1; likelihood--) {
    const rowLabel = document.createElement("div");
    rowLabel.className = "row-label";
    rowLabel.textContent = `L${likelihood}`;
    grid.appendChild(rowLabel);
    for (let impact = 1; impact <= 5; impact++) {
      const count = counts[likelihood - 1][impact - 1];
      const band = bandForScore(likelihood * impact);
      const div = document.createElement("div");
      div.className = "cell";
      div.style.background = BAND_COLORS[band]; // CSSOM write — CSP-safe (§boot)
      div.textContent = count || "";
      if (count > 0) {
        // Drill-down (§3): only counted cells are clickable; the click filters
        // the register to exactly this view's L×I pair.
        div.classList.add("clickable");
        div.title = `Filter register: ${heatmapView} L${likelihood} × I${impact} (${count} risk${count === 1 ? "" : "s"})`;
        div.addEventListener("click", () => toggleHeatmapFilter(likelihood, impact));
      }
      if (heatmapFilter && heatmapFilter.likelihood === likelihood && heatmapFilter.impact === impact) {
        div.classList.add("selected");
      }
      grid.appendChild(div);
    }
  }
}

function setHeatmapView(view) {
  if (heatmapView === view) return;
  heatmapView = view;
  $("#hm-view-inherent").classList.toggle("primary", view === "inherent");
  $("#hm-view-residual").classList.toggle("primary", view === "residual");
  $("#hm-view-inherent").setAttribute("aria-pressed", String(view === "inherent"));
  $("#hm-view-residual").setAttribute("aria-pressed", String(view === "residual"));
  // §3: switching views clears the drill-down — the filter's coordinates belong
  // to the previous view's scores.
  heatmapFilter = null;
  applyHeatmapFilter();
  renderHeatmap(riskRegisterCache);
}

function toggleHeatmapFilter(likelihood, impact) {
  const same = heatmapFilter && heatmapFilter.likelihood === likelihood && heatmapFilter.impact === impact;
  heatmapFilter = same ? null : { likelihood, impact };
  applyHeatmapFilter();
  renderHeatmap(riskRegisterCache); // move the selected outline (or drop it)
  if (!same) $("#register-panel").scrollIntoView({ behavior: "smooth", block: "start" });
}

// Show/hide register rows against the active filter; the banner always states
// both numbers so a filtered view is never mistaken for the whole register (§5).
function applyHeatmapFilter() {
  const banner = $("#heatmap-filter");
  const rows = $$("#risk-table tbody tr");
  if (!heatmapFilter) {
    banner.hidden = true;
    for (const tr of rows) tr.hidden = false;
    return;
  }
  const viewLabel = heatmapView === "residual" ? "residual" : "inherent";
  let shown = 0;
  for (const tr of rows) {
    const l = heatmapView === "residual" ? tr.dataset.residualL : tr.dataset.inherentL;
    const i = heatmapView === "residual" ? tr.dataset.residualI : tr.dataset.inherentI;
    const match = l !== "" && Number(l) === heatmapFilter.likelihood && Number(i) === heatmapFilter.impact;
    tr.hidden = !match;
    if (match) shown += 1;
  }
  $("#heatmap-filter-text").textContent =
    `Showing ${shown} of ${rows.length} registered risks — ${viewLabel} L${heatmapFilter.likelihood} × I${heatmapFilter.impact}`;
  banner.hidden = false;
}

$("#hm-view-inherent").addEventListener("click", () => setHeatmapView("inherent"));
$("#hm-view-residual").addEventListener("click", () => setHeatmapView("residual"));
$("#heatmap-filter-clear").addEventListener("click", () => {
  heatmapFilter = null;
  applyHeatmapFilter();
  renderHeatmap(riskRegisterCache); // drop the selected outline
});

// One-line register overview above the table; undecided treatments are part
// of the summary, never silently dropped.
async function loadRiskSummary() {
  try {
    const s = await api("/api/risk-summary");
    // Single source of truth for band boundaries (risk-heatmap.md §4): cache the
    // server's matrix so cell colours, legend ranges and the register hint agree.
    // On failure or a missing key, the built-in defaults stand — same values as
    // before this feature, never something invented.
    if (s.matrix && s.matrix.thresholds) {
      updateBandDisplays(s.matrix.thresholds);
    }
    const bands = s.by_inherent_band;
    const decided = Object.entries(s.by_treatment)
      .filter(([, count]) => count > 0)
      .map(([name, count]) => `${name} ${count}`)
      .join(", ");
    $("#risk-summary-hint").textContent =
      `${s.total} risk(s) · inherent low/med/high/crit: ` +
      `${bands.Low}/${bands.Medium}/${bands.High}/${bands.Critical}` +
      ` · treatment: ${decided || "none decided yet"}` +
      ` · linked to assessments: ${s.linked_to_assessment}` +
      ` · residual unscored: ${s.residual_unscored}` +
      // Derived at read time (treatment-link.md §3/§5); plain statement of the
      // recorded state, not a verdict on register health.
      ` · mitigate without tracked action: ${s.mitigate_untracked}`;
  } catch {
    $("#risk-summary-hint").textContent = "";
  }
}

// ---------------------------------------------------------------------------
// Corrective actions (spec: docs/specs/corrective-actions.md §9) — tracked
// treatments attached to register risks (ISO/IEC 27001:2022 cl. 10.2). The
// form attaches actions only to registered risks; candidates never appear in
// the risk select (§3.1). Overdue is computed server-side at read time and
// rendered as a badge — never stored, never inferred client-side.
// ---------------------------------------------------------------------------

let editingActionId = null;  // non-null while the form is in PATCH (update) mode
let riskRegisterCache = [];  // last loaded register — feeds the action risk select
let mitigateSuggestedRisk = null;  // risk awaiting an action suggestion (spec: treatment-link.md §4)

// Treatment→action linkage (spec: docs/specs/treatment-link.md §4). The banner
// is a suggestion, never an automation: "Create action" prefills the form as a
// draft — owner/due/description stay blank because they are human commitments.
// Nothing persists until the user submits the action form; Skip or reload
// leaves zero residue.
function showMitigateSuggestion(risk) {
  mitigateSuggestedRisk = risk;
  $("#mitigate-suggest-text").textContent =
    `Risk #${risk.id} — ${risk.title} was recorded with treatment mitigate. ` +
    `Track its remediation as a corrective action?`;
  $("#mitigate-suggest").hidden = false;
  $("#actions-panel").scrollIntoView({ behavior: "smooth", block: "start" });
  $("#mitigate-create-action").focus({ preventScroll: true });
}

function hideMitigateSuggestion() {
  mitigateSuggestedRisk = null;
  $("#mitigate-suggest").hidden = true;
}

$("#mitigate-create-action").addEventListener("click", () => {
  if (!mitigateSuggestedRisk) return;
  // Exit any edit mode first so the prefill is a fresh create (§4.2).
  setActionFormMode(null);
  $("#action-risk").value = String(mitigateSuggestedRisk.id);
  $("#action-title").value = mitigateSuggestedRisk.title;
  hideMitigateSuggestion();
  $("#action-title").focus({ preventScroll: true });
});

$("#mitigate-skip").addEventListener("click", hideMitigateSuggestion);

function fillActionRiskSelect() {
  const select = $("#action-risk");
  const previous = select.value;
  select.innerHTML = "";
  for (const r of riskRegisterCache) {
    const opt = document.createElement("option");
    opt.value = String(r.id);
    opt.textContent = `#${r.id} — ${r.title}`;
    select.appendChild(opt);
  }
  // Keep the current selection across reloads when the risk still exists.
  if (previous && Array.from(select.options).some((o) => o.value === previous)) {
    select.value = previous;
  }
}

function setActionFormMode(action) {
  editingActionId = action ? action.id : null;
  if (action) {
    // Prefill for full-replacement PATCH (§7.4). The risk select is disabled:
    // the API never reassigns an action to another risk (ActionIn has no risk_id).
    $("#action-risk").value = String(action.risk_id);
    $("#action-risk").disabled = true;
    $("#action-title").value = action.title;
    $("#action-desc").value = action.description || "";
    $("#action-owner").value = action.owner || "";
    $("#action-due").value = action.due_date || "";
    $("#action-status").value = action.status;
    $("#action-submit").textContent = "Save changes";
    $("#action-cancel-edit").hidden = false;
    $("#action-form-hint").hidden = false;
  } else {
    $("#action-form").reset();
    $("#action-risk").disabled = false;
    $("#action-submit").textContent = "Add action";
    $("#action-cancel-edit").hidden = true;
    $("#action-form-hint").hidden = true;
  }
}

$("#action-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const body = {
    title: $("#action-title").value,
    description: $("#action-desc").value || null,
    owner: $("#action-owner").value || null,
    due_date: $("#action-due").value || null,
    status: $("#action-status").value,
  };
  withBusy(submitButton(event), async () => {
    try {
      if (editingActionId != null) {
        // Full replacement (§7.4): every field travels in the body, so editing
        // never silently clears a field the form happens to leave blank.
        await api(`/api/actions/${editingActionId}`, { method: "PATCH", body });
        toast("Action updated");
      } else {
        const riskId = $("#action-risk").value;
        if (!riskId) {
          toast("Pick a risk first", "error");
          return;
        }
        await api(`/api/risks/${riskId}/actions`, { method: "POST", body });
        toast("Action added");
        loadRiskSummary(); // mitigate_untracked can drop — refresh the hint (fire-and-forget)
      }
      setActionFormMode(null);
      await loadActions();
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

$("#action-cancel-edit").addEventListener("click", () => setActionFormMode(null));

async function loadActions() {
  let actions = [];
  try {
    actions = await api("/api/corrective-actions");
  } catch (err) {
    toast(err.message, "error");
    return;
  }
  const tbody = $("#action-table tbody");
  tbody.innerHTML = "";
  if (!actions.length) {
    const tr = document.createElement("tr");
    const td = cell("No corrective actions yet.");
    td.colSpan = 6;
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }
  for (const a of actions) {
    const tr = document.createElement("tr");
    tr.appendChild(cell(a.risk_title));

    const actionTd = document.createElement("td");
    actionTd.textContent = a.title;
    if (a.description) {
      const note = document.createElement("div");
      note.className = "hint";
      note.textContent = a.description;
      actionTd.appendChild(note);
    }
    tr.appendChild(actionTd);

    tr.appendChild(cell(a.owner));

    const dueTd = document.createElement("td");
    if (a.due_date) {
      dueTd.appendChild(document.createTextNode(`${a.due_date} `));
      if (a.overdue) dueTd.appendChild(badge("overdue", "overdue"));
    } else {
      dueTd.textContent = "—";
    }
    tr.appendChild(dueTd);

    const statusTd = document.createElement("td");
    statusTd.appendChild(badge(actionStatusLabel(a.status), a.status));
    tr.appendChild(statusTd);

    const buttonsTd = document.createElement("td");
    const btnRow = document.createElement("div");
    btnRow.className = "btn-row";
    const editBtn = document.createElement("button");
    editBtn.className = "btn small";
    editBtn.textContent = "Edit";
    editBtn.addEventListener("click", () => {
      setActionFormMode(a);
      $("#action-form").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    const delBtn = document.createElement("button");
    delBtn.className = "btn small danger";
    delBtn.textContent = "Delete";
    delBtn.addEventListener("click", async () => {
      if (!confirm(`Delete action "${a.title}"?`)) return;
      try {
        await api(`/api/actions/${a.id}`, { method: "DELETE" });
        toast("Action deleted");
        if (editingActionId === a.id) setActionFormMode(null);
        await loadActions();
        loadRiskSummary(); // mitigate_untracked can rise again — refresh the hint
      } catch (err) {
        toast(err.message, "error");
      }
    });
    btnRow.appendChild(editBtn);
    btnRow.appendChild(delBtn);
    buttonsTd.appendChild(btnRow);
    tr.appendChild(buttonsTd);
    tbody.appendChild(tr);
  }
}

// Action export row: same mechanics as the register export — static endpoints,
// only the assessment filter changes their hrefs.
function refreshActionExportLinks() {
  const id = $("#action-export-assessment").value;
  const query = id ? `?assessment_id=${id}` : "";
  $("#action-dl-csv").href = `/api/corrective-actions.csv${query}`;
  $("#action-dl-pdf").href = `/api/corrective-actions.pdf${query}`;
  $("#action-dl-docx").href = `/api/corrective-actions.docx${query}`;
}

$("#action-export-assessment").addEventListener("change", refreshActionExportLinks);

// ---------------------------------------------------------------------------
// Calendar tab (spec: docs/specs/compliance-calendar.md §7)
// ---------------------------------------------------------------------------

let editingObligationId = null;

const CADENCE_LABELS = {
  monthly: "Monthly",
  quarterly: "Quarterly",
  semiannual: "Semiannual",
  annual: "Annual",
  biennial: "Biennial",
};

function setObligationFormMode(obligation) {
  editingObligationId = obligation ? obligation.id : null;
  if (obligation) {
    // Prefill for full-replacement PATCH (§5): every field travels in the body,
    // so editing never silently clears a field the form happens to leave blank.
    $("#cal-title").value = obligation.title;
    $("#cal-desc").value = obligation.description || "";
    $("#cal-framework").value = obligation.framework || "";
    $("#cal-cadence").value = obligation.cadence;
    $("#cal-anchor").value = obligation.anchor_date;
    $("#cal-owner").value = obligation.owner || "";
    $("#cal-notes").value = obligation.notes || "";
    $("#calendar-submit").textContent = "Save changes";
    $("#calendar-cancel-edit").hidden = false;
    $("#calendar-form-hint").hidden = false;
  } else {
    $("#calendar-form").reset();
    $("#calendar-submit").textContent = "Add obligation";
    $("#calendar-cancel-edit").hidden = true;
    $("#calendar-form-hint").hidden = true;
  }
}

$("#calendar-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const body = {
    title: $("#cal-title").value,
    description: $("#cal-desc").value || null,
    framework: $("#cal-framework").value || null,
    cadence: $("#cal-cadence").value,
    anchor_date: $("#cal-anchor").value,
    owner: $("#cal-owner").value || null,
    notes: $("#cal-notes").value || null,
  };
  withBusy(submitButton(event), async () => {
    try {
      if (editingObligationId != null) {
        await api(`/api/calendar/obligations/${editingObligationId}`, { method: "PATCH", body });
        toast("Obligation updated");
      } else {
        await api("/api/calendar/obligations", { method: "POST", body });
        toast("Obligation added");
      }
      setObligationFormMode(null);
      await loadCalendar();
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

$("#calendar-cancel-edit").addEventListener("click", () => setObligationFormMode(null));

function renderCalendarKpis(summary) {
  const row = $("#calendar-kpis");
  row.innerHTML = "";
  const items = [
    { label: "Obligations recorded", value: summary.total, cls: "" },
    { label: "Due within 30 days", value: summary.next_30_days, cls: summary.next_30_days > 0 ? "amber" : "" },
  ];
  // Cadence breakdown — all five always shown, zero counts included (engine §3.4).
  for (const [cadence, count] of Object.entries(summary.by_cadence)) {
    items.push({ label: `${CADENCE_LABELS[cadence] || cadence}`, value: count, cls: "" });
  }
  for (const item of items) {
    const div = document.createElement("div");
    div.className = `kpi ${item.cls}`;
    div.innerHTML = `<div class="value"></div><div class="label"></div>`;
    $(".value", div).textContent = String(item.value);
    $(".label", div).textContent = item.label;
    row.appendChild(div);
  }
}

async function loadCalendar() {
  let doc;
  try {
    doc = await api("/api/calendar");
  } catch (err) {
    toast(err.message, "error");
    return;
  }
  renderCalendarKpis(doc.summary);
  const tbody = $("#calendar-table tbody");
  tbody.innerHTML = "";
  if (!doc.rows.length) {
    // §6.5: empty means "nothing recorded" — never "no obligations" or "all clear".
    const tr = document.createElement("tr");
    const td = cell("No obligations recorded — add one below.");
    td.colSpan = 6;
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }
  // Rows arrive sorted by next_due (engine §3.4); render in that order.
  for (const o of doc.rows) {
    const tr = document.createElement("tr");
    if (o.in_window) tr.classList.add("due-soon");

    const dueTd = document.createElement("td");
    dueTd.appendChild(document.createTextNode(`${o.next_due} `));
    // Neutral chip for the day count; the amber row tint (due-soon) is the only
    // attention cue — no badge category implies urgency beyond that.
    dueTd.appendChild(badge(`in ${o.days_until_due}d`, "none"));
    tr.appendChild(dueTd);

    const titleTd = document.createElement("td");
    titleTd.textContent = o.title;
    if (o.description) {
      const note = document.createElement("div");
      note.className = "hint";
      note.textContent = o.description;
      titleTd.appendChild(note);
    }
    tr.appendChild(titleTd);

    const cadenceTd = document.createElement("td");
    cadenceTd.appendChild(badge(CADENCE_LABELS[o.cadence] || o.cadence, "cadence"));
    tr.appendChild(cadenceTd);

    // Framework is free text the operator records; blank means "not tied to a
    // framework" — rendered as an em dash, never guessed.
    tr.appendChild(cell(o.framework || "—"));
    tr.appendChild(cell(o.owner || "—"));

    const buttonsTd = document.createElement("td");
    const btnRow = document.createElement("div");
    btnRow.className = "btn-row";
    const editBtn = document.createElement("button");
    editBtn.className = "btn small";
    editBtn.textContent = "Edit";
    editBtn.addEventListener("click", () => {
      setObligationFormMode(o);
      $("#calendar-form").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    const delBtn = document.createElement("button");
    delBtn.className = "btn small danger";
    delBtn.textContent = "Delete";
    delBtn.addEventListener("click", async () => {
      if (!confirm(`Delete obligation "${o.title}"?`)) return;
      try {
        await api(`/api/calendar/obligations/${o.id}`, { method: "DELETE" });
        toast("Obligation deleted");
        if (editingObligationId === o.id) setObligationFormMode(null);
        await loadCalendar();
      } catch (err) {
        toast(err.message, "error");
      }
    });
    btnRow.appendChild(editBtn);
    btnRow.appendChild(delBtn);
    buttonsTd.appendChild(btnRow);
    tr.appendChild(buttonsTd);
    tbody.appendChild(tr);
  }
}

// ---------------------------------------------------------------------------
// Incidents tab (spec: docs/specs/breach-notification.md §7)
// ---------------------------------------------------------------------------

let editingIncidentId = null;

const HARM_LABELS = { significant_harm: "Significant harm", no_significant_harm: "No significant harm" };

function setIncidentFormMode(incident) {
  editingIncidentId = incident ? incident.id : null;
  if (incident) {
    // Prefill for full-replacement PATCH (§5): every field travels in the body,
    // so editing never silently clears a field the form happens to leave blank.
    $("#inc-title").value = incident.title;
    $("#inc-desc").value = incident.description || "";
    $("#inc-occurred").value = incident.occurred_on || "";
    $("#inc-aware").value = incident.became_aware_on || "";
    $("#inc-harm").value = incident.harm_assessment || "";
    $("#inc-count").value = incident.data_subjects_affected != null ? incident.data_subjects_affected : "";
    $("#inc-notified-comm").value = incident.notified_commissioner_on || "";
    $("#inc-notified-subjects").value = incident.notified_subjects_on || "";
    $("#inc-owner").value = incident.owner || "";
    $("#inc-notes").value = incident.notes || "";
    $("#incident-submit").textContent = "Save changes";
    $("#incident-cancel-edit").hidden = false;
    $("#incident-form-hint").hidden = false;
  } else {
    $("#incident-form").reset();
    $("#incident-submit").textContent = "Add incident";
    $("#incident-cancel-edit").hidden = true;
    $("#incident-form-hint").hidden = true;
  }
}

$("#incident-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const body = {
    title: $("#inc-title").value,
    description: $("#inc-desc").value || null,
    occurred_on: $("#inc-occurred").value || null,
    became_aware_on: $("#inc-aware").value || null,
    // Empty select value "" means undecided → null (spec §3.2); never coerced.
    harm_assessment: $("#inc-harm").value || null,
    data_subjects_affected: $("#inc-count").value === "" ? null : Number($("#inc-count").value),
    notified_commissioner_on: $("#inc-notified-comm").value || null,
    notified_subjects_on: $("#inc-notified-subjects").value || null,
    owner: $("#inc-owner").value || null,
    notes: $("#inc-notes").value || null,
  };
  withBusy(submitButton(event), async () => {
    try {
      if (editingIncidentId != null) {
        await api(`/api/incidents/${editingIncidentId}`, { method: "PATCH", body });
        toast("Incident updated");
      } else {
        await api("/api/incidents", { method: "POST", body });
        toast("Incident recorded");
      }
      setIncidentFormMode(null);
      await loadIncidents();
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

$("#incident-cancel-edit").addEventListener("click", () => setIncidentFormMode(null));

function renderIncidentKpis(summary) {
  const row = $("#incident-kpis");
  row.innerHTML = "";
  const items = [
    { label: "Incidents recorded", value: summary.total, cls: "" },
    { label: "Overdue notifications", value: summary.overdue_notifications, cls: summary.overdue_notifications > 0 ? "red" : "" },
    { label: "Pending notifications", value: summary.pending_notifications, cls: summary.pending_notifications > 0 ? "amber" : "" },
    { label: "Harm undecided", value: summary.harm_undecided, cls: "" },
  ];
  for (const item of items) {
    const div = document.createElement("div");
    div.className = `kpi ${item.cls}`;
    div.innerHTML = `<div class="value"></div><div class="label"></div>`;
    $(".value", div).textContent = String(item.value);
    $(".label", div).textContent = item.label;
    row.appendChild(div);
  }
}

// Channel chip text — mirrors the CLI renderer (_incident_channel_text in
// src/cli.py) so both surfaces state the same facts. States come from the engine
// at read time, never stored; a recorded notification act wins and shows its date.
function incidentChannelText(row, channelKey) {
  const channel = row[channelKey];
  switch (channel.state) {
    case "notified": {
      const recorded = channelKey === "commissioner"
        ? row.notified_commissioner_on : row.notified_subjects_on;
      return `notified ${recorded}`;
    }
    case "overdue": return `OVERDUE by ${channel.days_overdue}d`;
    case "pending":
      return channel.days_left === 0 ? "due today" : `due in ${channel.days_left}d`;
    case "unanchored": return "unanchored (record awareness)";
    case "undecided": return "assessment not made";
    case "not_required": return "not required (per assessment)";
    default: return "awaiting commissioner"; // significant harm, initial notification outstanding
  }
}

async function loadIncidents() {
  let doc;
  try {
    doc = await api("/api/incidents");
  } catch (err) {
    toast(err.message, "error");
    return;
  }
  renderIncidentKpis(doc.summary);

  // Notes block: engine honesty notes rendered verbatim — statutory-vs-guideline
  // distinction and empty-state meaning. Never hand-written in the frontend.
  const notesList = $("#incident-notes");
  notesList.innerHTML = "";
  for (const note of doc.notes) {
    const li = document.createElement("li");
    li.textContent = note;
    notesList.appendChild(li);
  }

  const tbody = $("#incident-table tbody");
  tbody.innerHTML = "";
  if (!doc.rows.length) {
    // §6 note 5: empty means "nothing recorded" — never "no breaches occurred".
    const tr = document.createElement("tr");
    const td = cell("No incidents recorded — add one below.");
    td.colSpan = 7;
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }
  // Rows arrive sorted by urgency (engine §3.4): overdue first, then pending by
  // soonest deadline, then unanchored/undecided. Render in that order.
  for (const i of doc.rows) {
    const tr = document.createElement("tr");
    if (i.commissioner.state === "overdue" || i.subjects.state === "overdue") {
      tr.classList.add("overdue-row");
    }

    const titleTd = document.createElement("td");
    titleTd.textContent = i.title;
    if (i.description) {
      const note = document.createElement("div");
      note.className = "hint";
      note.textContent = i.description;
      titleTd.appendChild(note);
    }
    // Recorded affected-subject count + significant-scale marker (guideline §5.3,
    // fires only from a recorded count — never inferred).
    if (i.data_subjects_affected != null) {
      const countNote = document.createElement("div");
      countNote.className = "hint";
      countNote.textContent = `${i.data_subjects_affected.toLocaleString()} data subjects affected` +
        (i.significant_scale ? " — significant scale (guideline §5.3)" : "");
      if (i.significant_scale) countNote.title = i.significant_scale_note || "";
      titleTd.appendChild(countNote);
    }
    tr.appendChild(titleTd);

    // Harm badge: undecided renders a neutral "Undecided" badge — never blank (§7).
    const harmTd = document.createElement("td");
    if (i.harm_assessment === "significant_harm") {
      harmTd.appendChild(badge(HARM_LABELS.significant_harm, "harm-significant"));
    } else if (i.harm_assessment === "no_significant_harm") {
      harmTd.appendChild(badge(HARM_LABELS.no_significant_harm, "harm-none"));
    } else {
      harmTd.appendChild(badge("Undecided", "none"));
    }
    tr.appendChild(harmTd);

    const commTd = document.createElement("td");
    commTd.appendChild(badge(incidentChannelText(i, "commissioner"), "none"));
    tr.appendChild(commTd);

    const subjTd = document.createElement("td");
    subjTd.appendChild(badge(incidentChannelText(i, "subjects"), "none"));
    tr.appendChild(subjTd);

    // Aware date is the computation anchor; blank means nothing recorded yet.
    tr.appendChild(cell(i.became_aware_on || "—"));
    tr.appendChild(cell(i.owner || "—"));

    const buttonsTd = document.createElement("td");
    const btnRow = document.createElement("div");
    btnRow.className = "btn-row";
    const editBtn = document.createElement("button");
    editBtn.className = "btn small";
    editBtn.textContent = "Edit";
    editBtn.addEventListener("click", () => {
      setIncidentFormMode(i);
      $("#incident-form").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    const delBtn = document.createElement("button");
    delBtn.className = "btn small danger";
    delBtn.textContent = "Delete";
    delBtn.addEventListener("click", async () => {
      if (!confirm(`Delete incident "${i.title}"?`)) return;
      try {
        await api(`/api/incidents/${i.id}`, { method: "DELETE" });
        toast("Incident deleted");
        if (editingIncidentId === i.id) setIncidentFormMode(null);
        await loadIncidents();
      } catch (err) {
        toast(err.message, "error");
      }
    });
    btnRow.appendChild(editBtn);
    btnRow.appendChild(delBtn);
    buttonsTd.appendChild(btnRow);
    tr.appendChild(buttonsTd);
    tbody.appendChild(tr);
  }
}

// ---------------------------------------------------------------------------
// Policy hub tab (spec: docs/specs/policy-hub.md §7)
// ---------------------------------------------------------------------------

let editingPolicyId = null;

function setPolicyFormMode(policy) {
  editingPolicyId = policy ? policy.id : null;
  if (policy) {
    // Prefill for full-replacement PATCH (§5): every field travels in the body,
    // so editing never silently clears a field the form happens to leave blank.
    $("#pol-title").value = policy.title;
    $("#pol-desc").value = policy.description || "";
    $("#pol-status").value = policy.status || "";  // NULL status -> "Not recorded"
    $("#pol-owner").value = policy.owner || "";
    $("#pol-control-ref").value = policy.control_ref || "";
    $("#pol-approved").value = policy.approved_on || "";
    $("#pol-reviewed").value = policy.last_reviewed_on || "";
    $("#pol-cadence").value = policy.review_cadence || "";
    $("#pol-notes").value = policy.notes || "";
    $("#policy-submit").textContent = "Save changes";
    $("#policy-cancel-edit").hidden = false;
    $("#policy-form-hint").hidden = false;
  } else {
    $("#policy-form").reset();
    $("#policy-submit").textContent = "Add policy";
    $("#policy-cancel-edit").hidden = true;
    $("#policy-form-hint").hidden = true;
  }
}

$("#policy-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const body = {
    title: $("#pol-title").value,
    description: $("#pol-desc").value || null,
    // Empty select value "" means unrecorded -> null (§6 note 2); never coerced to draft.
    status: $("#pol-status").value || null,
    owner: $("#pol-owner").value || null,
    control_ref: $("#pol-control-ref").value || null,
    approved_on: $("#pol-approved").value || null,
    last_reviewed_on: $("#pol-reviewed").value || null,
    review_cadence: $("#pol-cadence").value || null,
    notes: $("#pol-notes").value || null,
  };
  withBusy(submitButton(event), async () => {
    try {
      if (editingPolicyId != null) {
        await api(`/api/policies/${editingPolicyId}`, { method: "PATCH", body });
        toast("Policy updated");
      } else {
        await api("/api/policies", { method: "POST", body });
        toast("Policy recorded");
      }
      setPolicyFormMode(null);
      await loadPolicies();
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

$("#policy-cancel-edit").addEventListener("click", () => setPolicyFormMode(null));

function renderPolicyKpis(summary) {
  const row = $("#policy-kpis");
  row.innerHTML = "";
  const items = [
    { label: "Policies recorded", value: summary.total, cls: "" },
    { label: "Approved", value: summary.by_status.approved, cls: "" },
    { label: "Review overdue", value: summary.review_overdue, cls: summary.review_overdue > 0 ? "red" : "" },
    { label: "Status unrecorded", value: summary.by_status.unrecorded, cls: "" },
  ];
  for (const item of items) {
    const div = document.createElement("div");
    div.className = `kpi ${item.cls}`;
    div.innerHTML = `<div class="value"></div><div class="label"></div>`;
    $(".value", div).textContent = String(item.value);
    $(".label", div).textContent = item.label;
    row.appendChild(div);
  }
}

// Status badge — mirrors the CLI renderer (_policy_status_text in src/cli.py):
// NULL renders "Unrecorded" with a dashed border, never as "Draft" (§6 note 2).
const POLICY_STATUS_CLASSES = { draft: "", approved: "approved", retired: "retired" };

function policyStatusBadge(status) {
  if (status == null) return badge("Unrecorded", "unrecorded");
  const label = status.charAt(0).toUpperCase() + status.slice(1);
  return badge(label, POLICY_STATUS_CLASSES[status] ?? "");
}

// Review-state badge — mirrors the CLI's _policy_review_text; wording per spec §7.
// Computed at read time (single step forward from the recorded review), so the
// badge carries a tooltip marking it as derived, never stored.
const REVIEW_COMPUTED_TIP = "Computed at read time from recorded review history and cadence — one step forward.";

function policyReviewBadge(row) {
  if (row.review_overdue) {
    const b = badge(`Review overdue - ${row.days_overdue} days`, "overdue");
    b.title = REVIEW_COMPUTED_TIP;
    return b;
  }
  if (row.next_review_due != null) {
    const b = badge(`Due ${row.next_review_due}`, "");
    b.title = REVIEW_COMPUTED_TIP;
    return b;
  }
  // Not derivable: status/review-date/cadence not all recorded — an honest absence.
  return cell("—");
}

async function loadPolicies() {
  let doc;
  try {
    doc = await api("/api/policies");
  } catch (err) {
    toast(err.message, "error");
    return;
  }
  renderPolicyKpis(doc.summary);

  // Engine disclaimer rendered verbatim — never hand-written in the frontend.
  $("#policy-disclaimer").textContent = doc.disclaimer || "";

  const tbody = $("#policy-table tbody");
  tbody.innerHTML = "";
  if (!doc.rows.length) {
    // §6 note 5: empty means "nothing recorded" — never "no policies exist".
    const tr = document.createElement("tr");
    const td = cell("No policies recorded — add one below.");
    td.colSpan = 9;
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }
  // Rows arrive sorted overdue-first (engine §3.4): most days overdue first,
  // then upcoming by due date, then non-derivable alphabetically. Render in order.
  for (const p of doc.rows) {
    const tr = document.createElement("tr");
    if (p.review_overdue) tr.classList.add("overdue-row");

    const titleTd = document.createElement("td");
    titleTd.textContent = p.title;
    if (p.description) {
      const note = document.createElement("div");
      note.className = "hint";
      note.textContent = p.description;
      titleTd.appendChild(note);
    }
    // Factual control pointer (e.g. A.5.1), recorded by a human — shown as-is,
    // not validated against the catalog (§2).
    if (p.control_ref) {
      const refNote = document.createElement("div");
      refNote.className = "hint";
      refNote.textContent = `Control ref: ${p.control_ref}`;
      titleTd.appendChild(refNote);
    }
    tr.appendChild(titleTd);

    const statusTd = document.createElement("td");
    statusTd.appendChild(policyStatusBadge(p.status));
    tr.appendChild(statusTd);

    tr.appendChild(cell(p.owner || "—"));
    tr.appendChild(cell(p.approved_on || "—"));
    tr.appendChild(cell(p.last_reviewed_on || "—"));
    tr.appendChild(cell(p.review_cadence || "—"));
    // Computed column: the date itself is a derivation, marked with the tooltip.
    const dueTd = cell(p.next_review_due || "—");
    if (p.next_review_due != null) dueTd.title = REVIEW_COMPUTED_TIP;
    tr.appendChild(dueTd);

    const reviewTd = document.createElement("td");
    reviewTd.appendChild(policyReviewBadge(p));
    tr.appendChild(reviewTd);

    const buttonsTd = document.createElement("td");
    const btnRow = document.createElement("div");
    btnRow.className = "btn-row";
    const editBtn = document.createElement("button");
    editBtn.className = "btn small";
    editBtn.textContent = "Edit";
    editBtn.addEventListener("click", () => {
      setPolicyFormMode(p);
      $("#policy-form").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    const delBtn = document.createElement("button");
    delBtn.className = "btn small danger";
    delBtn.textContent = "Delete";
    delBtn.addEventListener("click", async () => {
      if (!confirm(`Delete policy "${p.title}"?`)) return;
      try {
        await api(`/api/policies/${p.id}`, { method: "DELETE" });
        toast("Policy deleted");
        if (editingPolicyId === p.id) setPolicyFormMode(null);
        await loadPolicies();
      } catch (err) {
        toast(err.message, "error");
      }
    });
    btnRow.appendChild(editBtn);
    btnRow.appendChild(delBtn);
    buttonsTd.appendChild(btnRow);
    tr.appendChild(buttonsTd);
    tbody.appendChild(tr);
  }
}

// ---------------------------------------------------------------------------
// TPSA tab
// ---------------------------------------------------------------------------

const CLASS_LABELS = { technical: "Technical", organizational: "Organizational", compliance: "Compliance" };

$("#vendor-form").addEventListener("submit", (event) => {
  event.preventDefault();
  withBusy(submitButton(event), async () => {
    try {
      const vendor = await api("/api/tpsa/vendors", {
        method: "POST",
        body: {
          name: $("#vendor-name").value,
          service: $("#vendor-service").value || null,
          criticality: $("#vendor-criticality").value,
        },
      });
      $("#vendor-form").reset();
      toast(`Added vendor "${vendor.name}"`);
      await loadVendors();
      await openVendor(vendor.id);
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

async function loadVendors() {
  let vendors = [];
  try {
    vendors = await api("/api/tpsa/vendors");
  } catch (err) {
    toast(err.message, "error");
    return;
  }
  const tbody = $("#vendor-table tbody");
  tbody.innerHTML = "";
  if (!vendors.length) {
    const tr = document.createElement("tr");
    const td = cell("No vendors yet — add one above.");
    td.colSpan = 5;
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }
  for (const v of vendors) {
    const tr = document.createElement("tr");
    tr.classList.add("clickable");
    tr.addEventListener("click", () => openVendor(v.id));
    tr.appendChild(cell(v.name));
    tr.appendChild(cell(v.service));
    const critTd = document.createElement("td");
    const critClass = v.criticality === "high" ? "high" : v.criticality === "low" ? "low" : "medium";
    critTd.appendChild(badge(`${critClass[0].toUpperCase()}${critClass.slice(1)} criticality`, critClass));
    tr.appendChild(critTd);
    tr.appendChild(cell(`${v.answered}/15`));
    const actionsTd = document.createElement("td");
    const delBtn = document.createElement("button");
    delBtn.className = "btn small danger";
    delBtn.textContent = "Delete";
    delBtn.addEventListener("click", async (event) => {
      event.stopPropagation();
      if (!confirm(`Delete vendor "${v.name}" and all its answers?`)) return;
      try {
        await api(`/api/tpsa/vendors/${v.id}`, { method: "DELETE" });
        toast("Vendor deleted");
        if (state.currentVendorId === v.id) {
          state.currentVendorId = null;
          $("#vendor-detail").hidden = true;
        }
        await loadVendors();
      } catch (err) {
        toast(err.message, "error");
      }
    });
    actionsTd.appendChild(delBtn);
    tr.appendChild(actionsTd);
    tbody.appendChild(tr);
  }
}

async function openVendor(vendorId) {
  state.currentVendorId = vendorId;
  $("#score-result").hidden = true;
  try {
    const [vendor, questionnaire] = await Promise.all([
      api(`/api/tpsa/vendors/${vendorId}`),
      api("/api/tpsa/questionnaire"),
    ]);
    $("#vendor-detail").hidden = false;
    $("#vendor-detail-title").textContent = `${vendor.name}${vendor.service ? ` — ${vendor.service}` : ""}`;
    $("#btn-tpsa-report").href = `/api/tpsa/vendors/${vendorId}/report.md`;

    const answersById = Object.fromEntries(vendor.responses.map((r) => [r.question_id, r]));
    const tbody = $("#questionnaire-table tbody");
    tbody.innerHTML = "";
    let lastClass = null;
    for (const q of questionnaire.questions) {
      if (q.class !== lastClass) {
        lastClass = q.class;
        const headerRow = document.createElement("tr");
        const th = document.createElement("td");
        th.colSpan = 4;
        th.textContent = CLASS_LABELS[q.class] || q.class;
        th.style.cssText = "color:var(--accent);font-weight:600;padding-top:12px;border-bottom:none;";
        headerRow.appendChild(th);
        tbody.appendChild(headerRow);
      }
      const answer = answersById[q.id];
      const tr = document.createElement("tr");
      tr.appendChild(cell(q.id));
      tr.appendChild(cell(q.text));

      const scoreSelect = document.createElement("select");
      const blank = document.createElement("option");
      blank.value = "";
      blank.textContent = "—";
      scoreSelect.appendChild(blank);
      for (let v = 0; v <= 5; v++) {
        const opt = document.createElement("option");
        opt.value = String(v);
        opt.textContent = String(v);
        scoreSelect.appendChild(opt);
      }
      if (answer) scoreSelect.value = String(answer.score);
      scoreSelect.dataset.questionId = q.id;
      scoreSelect.className = "tpsa-score";
      tr.appendChild(scoreSelect);

      const notesInput = document.createElement("input");
      notesInput.type = "text";
      notesInput.value = answer ? (answer.notes || "") : "";
      notesInput.placeholder = "Notes";
      notesInput.dataset.questionId = q.id;
      notesInput.className = "tpsa-notes";
      tr.appendChild(notesInput);
      tbody.appendChild(tr);
    }

    // Save button under the questionnaire.
    const saveRow = document.createElement("tr");
    const saveTd = document.createElement("td");
    saveTd.colSpan = 4;
    const saveBtn = document.createElement("button");
    saveBtn.className = "btn primary";
    saveBtn.textContent = "Save answers";
    saveBtn.addEventListener("click", () => saveVendorAnswers(vendorId));
    saveTd.appendChild(saveBtn);
    saveRow.appendChild(saveTd);
    tbody.appendChild(saveRow);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function saveVendorAnswers(vendorId) {
  const items = [];
  $$("#questionnaire-table .tpsa-score").forEach((select) => {
    if (!select.value) return; // unanswered questions are skipped
    const notes = $(`#questionnaire-table .tpsa-notes[data-question-id="${CSS.escape(select.dataset.questionId)}"]`);
    items.push({
      question_id: select.dataset.questionId,
      score: Number(select.value),
      notes: notes ? (notes.value || null) : null,
    });
  });
  if (!items.length) { toast("No answers to save", "error"); return; }
  try {
    const result = await api(`/api/tpsa/vendors/${vendorId}/responses`, { method: "PUT", body: items });
    toast(`Saved ${result.answered}/${result.total} answers`);
    await loadVendors();
  } catch (err) {
    toast(err.message, "error");
  }
}

$("#btn-score-vendor").addEventListener("click", async () => {
  if (!state.currentVendorId) return;
  try {
    const result = await api(`/api/tpsa/vendors/${state.currentVendorId}/score`, { method: "POST" });
    renderScoreResult(result);
  } catch (err) {
    toast(err.message, "error");
  }
});

function renderScoreResult(result) {
  const box = $("#score-result");
  box.hidden = false;
  box.innerHTML = "";
  const kpiRow = document.createElement("div");
  kpiRow.className = "kpi-row small";

  const ratingLabel = result.rating ? `${result.rating.label} (${result.rating.min}+)` : "—";
  const items = [
    { label: "Overall score", value: result.overall_score.toFixed(2), cls: result.overall_score >= 3.5 ? "green" : result.overall_score >= 2 ? "amber" : "red" },
    { label: "Rating", value: ratingLabel, cls: "" },
  ];
  for (const [cls, avg] of Object.entries(result.class_averages)) {
    items.push({ label: `${CLASS_LABELS[cls] || cls} average`, value: avg.toFixed(2), cls: "" });
  }
  for (const item of items) {
    const div = document.createElement("div");
    div.className = `kpi ${item.cls}`;
    div.innerHTML = `<div class="value"></div><div class="label"></div>`;
    $(".value", div).textContent = item.value;
    $(".label", div).textContent = item.label;
    kpiRow.appendChild(div);
  }
  box.appendChild(kpiRow);

  if (result.concerns.length) {
    const heading = document.createElement("h3");
    heading.textContent = `Concerns (score ≤ 2): ${result.concerns.length}`;
    box.appendChild(heading);
    const table = document.createElement("table");
    table.className = "table compact";
    const tbody = document.createElement("tbody");
    for (const c of result.concerns) {
      const tr = document.createElement("tr");
      tr.appendChild(cell(c.id));
      tr.appendChild(cell(c.text));
      const scoreTd = document.createElement("td");
      scoreTd.appendChild(badge(String(c.score), "not_implemented"));
      tr.appendChild(scoreTd);
      tr.appendChild(cell(c.notes));
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    box.appendChild(table);
  }
}

$("#btn-load-tpsa-example").addEventListener("click", async () => {
  if (!state.currentVendorId) return;
  try {
    const example = await api("/api/example/tpsa-answers");
    const items = Object.entries(example.responses).map(([question_id, v]) => ({
      question_id,
      score: typeof v === "number" ? v : v.score,
      notes: typeof v === "number" ? null : (v.notes || null),
    }));
    await api(`/api/tpsa/vendors/${state.currentVendorId}/responses`, { method: "PUT", body: items });
    toast(`Loaded ${items.length} example answers`);
    await loadVendors();
    await openVendor(state.currentVendorId);
  } catch (err) {
    toast(err.message, "error");
  }
});

// ---------------------------------------------------------------------------
// Compliance summary (assessment detail)
// ---------------------------------------------------------------------------

$("#btn-summary").addEventListener("click", async () => {
  const id = state.currentAssessmentId;
  if (!id) return;
  const btn = $("#btn-summary");
  const box = $("#summary-result");
  const content = $("#summary-content");
  btn.disabled = true;
  box.hidden = false;
  const badge = $("#summary-badge");
  badge.textContent = "Working…";
  badge.className = "badge";
  content.className = "";
  content.textContent = "Composing report from assessment data…";
  try {
    const result = await api(`/api/assessments/${id}/summary`, { method: "POST" });
    if (result.ai_generated) {
      badge.textContent = "AI narrative + engine data";
      badge.className = "badge implemented";
    } else {
      badge.textContent = "Deterministic report (AI offline)";
      badge.className = "badge not_applicable";
    }
    $("#summary-download").href = result.download_url;
    content.textContent = "";
    const md = document.createElement("div");
    md.className = "summary-md";
    md.textContent = result.markdown;
    content.appendChild(md);
    if (result.cited_ids && result.cited_ids.length) {
      const cited = document.createElement("div");
      cited.className = "sources";
      cited.textContent = `Verified control citations: ${result.cited_ids.join(", ")}`;
      content.appendChild(cited);
    }
  } catch (err) {
    content.className = "summary-error";
    content.textContent = err.message;
  } finally {
    btn.disabled = false;
  }
});

// ---------------------------------------------------------------------------
// AI chat tab
// ---------------------------------------------------------------------------

// Example prompt chips: one per loaded framework, phrased as neutral catalog
// questions. /api/chat grounds answers in catalog excerpts only — never workspace
// data — so examples must be answerable from catalog content (docs/specs/
// dashboard-chart-polish.md §5). Clicking fills the question box; no auto-submit.
function renderChatExamples() {
  const wrap = $("#chat-examples");
  wrap.innerHTML = "";
  for (const fw of state.frameworks) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip";
    chip.textContent = `What does ${fw.name} say about access control?`;
    chip.addEventListener("click", () => {
      const question = $("#chat-question");
      question.value = chip.textContent;
      question.focus();
    });
    wrap.appendChild(chip);
  }
}

$("#chat-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = $("#chat-question").value.trim();
  if (!question) return;
  const answerBox = $("#chat-answer");
  answerBox.hidden = false;
  answerBox.className = "";
  answerBox.textContent = "Thinking…";
  $("#chat-ask").disabled = true;
  try {
    const result = await api("/api/chat", {
      method: "POST",
      body: {
        question,
        framework: $("#chat-framework").value || null,
        use_context: $("#chat-context").checked,
      },
    });
    answerBox.textContent = "";
    const text = document.createElement("div");
    text.textContent = result.answer;
    answerBox.appendChild(text);
    if (result.sources && result.sources.length) {
      const sources = document.createElement("div");
      sources.className = "sources";
      sources.textContent = `Sources: ${result.sources.map((s) => `${s.framework} ${s.id}`).join(", ")}`;
      answerBox.appendChild(sources);
    }
  } catch (err) {
    answerBox.className = "error";
    answerBox.textContent = err.message;
  } finally {
    $("#chat-ask").disabled = false;
  }
});

// ---------------------------------------------------------------------------
// Unified View — side-by-side control database across every catalog
// ---------------------------------------------------------------------------

async function loadUnified() {
  try {
    if (!state.unified) state.unified = await api("/api/unified");
  } catch (err) {
    toast(err.message, "error");
    return;
  }
  renderUnified();
}

function fwName(key) {
  const fw = state.frameworks.find((f) => f.key === key);
  return fw ? fw.name : key;
}

// Rows currently in the grid with a pre-lowercased search haystack, so typing
// filters without rebuilding ~1,200 DOM nodes per keystroke.
let uniRowRegistry = [];

function renderUnified() {
  const data = state.unified;
  $("#uni-disclaimer").textContent = data.disclaimer;
  const total = data.columns.reduce((sum, col) => sum + col.control_count, 0);
  $("#uni-count").textContent = `${data.columns.length} frameworks · ${total.toLocaleString("en-US")} assessable units`;
  renderUniFocusBanner(data);
  renderUnifiedColumnChips(data);
  renderUnifiedLinkChips(data);
  renderUnifiedGrid(data);
  applyUniFilter();
  renderUniDetail();
}

// When the Connection Map (or a link chip) focuses one framework pair, the grid
// narrows to exactly those two columns so their curated pairs are the whole story.
function renderUniFocusBanner(data) {
  const banner = $("#uni-focus");
  if (!state.uniFocus) { banner.hidden = true; return; }
  const { source, target } = state.uniFocus;
  const pairLinks = data.links.filter((l) =>
    (l.source_framework === source && l.target_framework === target) ||
    (l.source_framework === target && l.target_framework === source));
  const verified = pairLinks.filter((l) => l.verification === "verified").length;
  $("#uni-focus-label").textContent =
    `Focused on ${fwName(source)} ↔ ${fwName(target)} · ${pairLinks.length} curated pairs · ${verified} verified`;
  banner.hidden = false;
}

// Click-through entry point: narrow the Unified View to one framework pair.
function openUnifiedFocus(source, target) {
  state.uniFocus = { source, target };
  state.uniExcluded.delete(source);
  state.uniExcluded.delete(target);
  activateTab("unified");
  if (!state.unified) loadUnified();
  else renderUnified();
}

$("#uni-focus-clear").addEventListener("click", () => {
  state.uniFocus = null;
  if (state.unified) renderUnified();
});

function renderUnifiedColumnChips(data) {
  const wrap = $("#uni-column-chips");
  wrap.innerHTML = "";
  for (const col of data.columns) {
    const chip = document.createElement("button");
    chip.type = "button";
    const off = state.uniExcluded.has(col.framework);
    chip.className = "chip" + (off ? " off" : "");
    chip.textContent = `${col.name} (${col.control_count})`;
    chip.title = off ? "Hidden — click to show this column" : "Click to hide this column";
    chip.addEventListener("click", () => {
      if (state.uniFocus) state.uniFocus = null; // toggling a column exits the focused-pair view
      if (state.uniExcluded.has(col.framework)) state.uniExcluded.delete(col.framework);
      else state.uniExcluded.add(col.framework);
      renderUnified();
    });
    wrap.appendChild(chip);
  }
}

function renderUnifiedLinkChips(data) {
  const wrap = $("#uni-link-chips");
  wrap.innerHTML = "";
  // Aggregate entries into one chip per framework pair so the summary stays readable.
  const pairs = new Map();
  for (const link of data.links) {
    const key = `${link.source_framework}|${link.target_framework}`;
    if (!pairs.has(key)) {
      pairs.set(key, { source: link.source_framework, target: link.target_framework, total: 0, verified: 0 });
    }
    const pair = pairs.get(key);
    pair.total += 1;
    if (link.verification === "verified") pair.verified += 1;
  }
  for (const pair of pairs.values()) {
    const candidate = pair.total - pair.verified;
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip link-chip " + (candidate > 0 ? "warn" : "ok");
    let text = `${fwName(pair.source)} ↔ ${fwName(pair.target)} · ${pair.total} curated pairs · ${pair.verified} verified`;
    if (candidate) text += ` · ${candidate} candidate`;
    chip.textContent = text;
    chip.title = "Click to focus the Unified View on this framework pair";
    chip.addEventListener("click", () => openUnifiedFocus(pair.source, pair.target));
    wrap.appendChild(chip);
  }
}

function renderUnifiedGrid(data) {
  const grid = $("#uni-grid");
  grid.innerHTML = "";
  uniRowRegistry = [];
  // A focused pair overrides the column chips: exactly those two columns show.
  const visible = data.columns.filter((col) => state.uniFocus
    ? col.framework === state.uniFocus.source || col.framework === state.uniFocus.target
    : !state.uniExcluded.has(col.framework));

  if (!visible.length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = "All columns are hidden — enable at least one framework above.";
    grid.appendChild(empty);
    return;
  }

  // Index curated links by "framework|controlId" so linked rows can be marked.
  const linkIndex = new Map();
  for (const link of data.links) {
    for (const [fwKey, id] of [[link.source_framework, link.source_id], [link.target_framework, link.target_id]]) {
      const key = `${fwKey}|${id}`;
      if (!linkIndex.has(key)) linkIndex.set(key, []);
      linkIndex.get(key).push(link);
    }
  }

  for (const col of visible) {
    const colEl = document.createElement("div");
    colEl.className = "uni-col";

    const head = document.createElement("div");
    head.className = "uni-col-head";
    const h3 = document.createElement("h3");
    h3.textContent = col.name;
    head.appendChild(h3);
    const meta = document.createElement("div");
    meta.className = "uni-col-meta";
    meta.textContent = `v${col.version} · ${col.publisher} · ${col.control_count} ${pluralize(col.unit)}`;
    head.appendChild(meta);
    if (col.scope_status !== "complete") {
      const scope = document.createElement("span");
      scope.className = "chip warn";
      scope.textContent = col.scope_label || "Partial scope";
      if (col.scope_detail) scope.title = col.scope_detail;
      head.appendChild(scope);
    }
    colEl.appendChild(head);

    const body = document.createElement("div");
    body.className = "uni-col-body";
    for (const control of col.controls) {
      const row = document.createElement("div");
      row.className = "uni-row";
      const links = linkIndex.get(`${col.framework}|${control.id}`) || [];
      if (links.length) {
        row.classList.add(links.some((l) => l.verification === "verified") ? "linked-verified" : "linked-candidate");
      }

      const idSpan = document.createElement("span");
      idSpan.className = "uni-row-id";
      idSpan.textContent = control.id;
      row.appendChild(idSpan);

      const titleSpan = document.createElement("span");
      titleSpan.className = "uni-row-title";
      titleSpan.textContent = control.title || control.statement.slice(0, 140);
      row.appendChild(titleSpan);

      if (links.length) {
        const badge = document.createElement("span");
        const allVerified = links.every((l) => l.verification === "verified");
        badge.className = "badge " + (allVerified ? "implemented" : "partial");
        const rels = [...new Set(links.map((l) => data.relationship_labels[l.relationship] || l.relationship))];
        badge.textContent = `${rels.join(", ")} · ${allVerified ? "verified" : "candidate"}`;
        row.appendChild(badge);
      }

      if (state.showStatements && control.statement) {
        const stmt = document.createElement("div");
        stmt.className = "uni-row-statement";
        stmt.textContent = control.statement;
        row.appendChild(stmt);
      }

      row.addEventListener("click", () => {
        state.uniSelected = { fw: col.framework, id: control.id };
        renderUniDetail();
      });

      body.appendChild(row);
      uniRowRegistry.push({ el: row, fw: col.framework, id: control.id, haystack: `${control.id} ${control.title} ${control.statement}`.toLowerCase() });
    }
    colEl.appendChild(body);
    grid.appendChild(colEl);
  }
}

function renderUniDetail() {
  const panel = $("#uni-detail");
  const body = $("#uni-detail-body");
  body.innerHTML = "";
  const data = state.unified;
  if (!state.uniSelected || !data) { panel.hidden = true; return; }

  const col = data.columns.find((c) => c.framework === state.uniSelected.fw);
  const control = col && col.controls.find((c) => c.id === state.uniSelected.id);
  if (!col || !control) { state.uniSelected = null; panel.hidden = true; return; }

  $("#uni-detail-title").textContent = `${control.id} — ${col.name}`;
  panel.hidden = false;

  const fwP = document.createElement("p");
  fwP.className = "meta";
  fwP.textContent = `${col.name} · v${col.version} · ${col.publisher}`;
  body.appendChild(fwP);

  const titleP = document.createElement("h4");
  titleP.textContent = control.title || control.id;
  body.appendChild(titleP);

  if (control.group) {
    const groupP = document.createElement("p");
    groupP.className = "meta";
    groupP.textContent = `Group: ${control.group}`;
    body.appendChild(groupP);
  }

  const stmtP = document.createElement("p");
  stmtP.className = "uni-detail-statement";
  stmtP.textContent = control.statement;
  body.appendChild(stmtP);

  // Every curated link touching this row: counterpart, relationship, verification,
  // rationale and the primary sources the pair was verified against.
  const links = data.links.filter((l) =>
    (l.source_framework === col.framework && l.source_id === control.id) ||
    (l.target_framework === col.framework && l.target_id === control.id));
  const linkTitle = document.createElement("h4");
  linkTitle.textContent = `Curated mappings (${links.length})`;
  body.appendChild(linkTitle);
  if (!links.length) {
    const none = document.createElement("p");
    none.className = "hint";
    none.textContent = "No curated cross-framework mapping for this unit yet — candidate mappings are never inferred automatically.";
    body.appendChild(none);
    return;
  }

  for (const link of links) {
    const otherFw = link.source_framework === col.framework ? link.target_framework : link.source_framework;
    const otherId = link.source_framework === col.framework ? link.target_id : link.source_id;
    const block = document.createElement("div");
    block.className = "uni-detail-link";

    const head = document.createElement("div");
    head.className = "uni-detail-link-head";
    const target = document.createElement("strong");
    target.textContent = `${fwName(otherFw)} · ${otherId}`;
    head.appendChild(target);
    head.appendChild(badge(data.relationship_labels[link.relationship] || link.relationship, "basis"));
    head.appendChild(badge(link.verification === "verified" ? "Verified" : "Candidate", link.verification));
    block.appendChild(head);

    const rationale = document.createElement("p");
    rationale.className = "meta";
    rationale.textContent = link.rationale;
    block.appendChild(rationale);

    if (Array.isArray(link.verified_against) && link.verified_against.length) {
      const srcTitle = document.createElement("p");
      srcTitle.className = "meta";
      const strong = document.createElement("strong");
      strong.textContent = "Verified against: ";
      srcTitle.appendChild(strong);
      srcTitle.appendChild(document.createTextNode(link.verified_against.join(" · ")));
      block.appendChild(srcTitle);
    }
    body.appendChild(block);
  }
}

$("#uni-detail-close").addEventListener("click", () => {
  state.uniSelected = null;
  renderUniDetail();
});

function applyUniFilter() {
  if (!state.unified) return;
  const needle = $("#uni-search").value.trim().toLowerCase();
  let shown = 0;
  for (const entry of uniRowRegistry) {
    const match = !needle || entry.haystack.includes(needle);
    entry.el.hidden = !match;
    if (match) shown += 1;
  }
  if (needle) {
    $("#uni-count").textContent = `${shown.toLocaleString("en-US")} matching units`;
  } else {
    const total = state.unified.columns.reduce((sum, col) => sum + col.control_count, 0);
    $("#uni-count").textContent = `${state.unified.columns.length} frameworks · ${total.toLocaleString("en-US")} assessable units`;
  }
}

$("#uni-search").addEventListener("input", () => { if (state.unified) applyUniFilter(); });
$("#uni-statements").addEventListener("click", () => {
  state.showStatements = !state.showStatements;
  $("#uni-statements").textContent = state.showStatements ? "Hide statements" : "Show statements";
  if (state.unified) renderUnified();
});

// ---------------------------------------------------------------------------
// Connection Map — framework-level graph. Hand-rolled SVG because Chart.js v4
// has no network plugin and the dashboard must stay dependency-free/offline.
// ---------------------------------------------------------------------------

const SVG_NS = "http://www.w3.org/2000/svg";

const DOMAIN_COLORS = {
  infosec: "#4f8ef7",
  "ai-governance": "#7b61ff",
  "malaysian-regulation": "#2fbf71",
  other: "#93a0b8",
};

// Presentational cluster centres — layout only, never an assessed relationship.
const DOMAIN_CENTERS = {
  infosec: { x: 235, y: 220 },
  "ai-governance": { x: 765, y: 220 },
  "malaysian-regulation": { x: 500, y: 470 },
  other: { x: 500, y: 120 },
};

let connSelection = null; // { type: "node" | "edge", key } or null

// Compact labels for the framework matrix — full catalog names are too long
// for grid headers. Canonical keys stay untouched; only display is shortened.
const COMPACT_FW_LABELS = {
  "bnm-rmit": "BNM RMiT",
  "cis-controls": "CIS v8",
  "genai-profile": "GenAI Profile",
  "iso27001": "ISO 27001",
  "iso42001": "ISO 42001",
  "mas-trm": "MAS TRM",
  "nist-ai-rmf": "NIST AI RMF",
  "nist-csf": "NIST CSF 2.0",
  "nist-sp800-53": "NIST 800-53",
  "pdpa": "PDPA (Act 709)",
};

function fwShort(key) { return COMPACT_FW_LABELS[key] || fwName(key); }

// Floating tooltip for the SVG map — richer than native <title> and built with
// textContent only (no innerHTML), matching the rest of the dashboard.
const connTooltip = $("#conn-tooltip");

function showConnTooltip(entries, event) {
  connTooltip.textContent = "";
  for (const entry of entries) {
    const p = document.createElement("p");
    if (entry.strong) {
      const s = document.createElement("strong");
      s.textContent = entry.text;
      p.appendChild(s);
    } else {
      p.textContent = entry.text;
    }
    connTooltip.appendChild(p);
  }
  connTooltip.hidden = false;
  moveConnTooltip(event);
}

function moveConnTooltip(event) {
  const pad = 14;
  const rect = connTooltip.getBoundingClientRect();
  let x = event.clientX + pad;
  let y = event.clientY + pad;
  if (x + rect.width > window.innerWidth - 8) x = event.clientX - rect.width - pad;
  if (y + rect.height > window.innerHeight - 8) y = event.clientY - rect.height - pad;
  connTooltip.style.left = `${Math.max(4, x)}px`;
  connTooltip.style.top = `${Math.max(4, y)}px`;
}

function hideConnTooltip() { connTooltip.hidden = true; }

async function loadConnections() {
  try {
    if (!state.connections) state.connections = await api("/api/connections");
  } catch (err) {
    toast(err.message, "error");
    return;
  }
  renderConnections();
}

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attrs)) el.setAttribute(name, String(value));
  return el;
}

function connLayout(data) {
  const byDomain = new Map();
  for (const node of data.nodes) {
    if (!byDomain.has(node.domain)) byDomain.set(node.domain, []);
    byDomain.get(node.domain).push(node);
  }
  const positions = new Map();
  for (const [domain, members] of byDomain) {
    const center = DOMAIN_CENTERS[domain] || DOMAIN_CENTERS.other;
    const radius = members.length > 1 ? 92 : 0;
    members.forEach((node, i) => {
      const angle = -Math.PI / 2 + (i * 2 * Math.PI) / members.length;
      positions.set(node.key, { x: center.x + radius * Math.cos(angle), y: center.y + radius * Math.sin(angle) });
    });
  }
  return { positions, byDomain };
}

function edgeColor(edge) {
  if (edge.kind === "structural") return "#2fbf71";
  if (edge.verified > 0) return "#4f8ef7";
  return "#f0a72e";
}

function renderConnections() {
  const data = state.connections;
  $("#conn-disclaimer").textContent = data.disclaimer;
  // "Verified" in the headline means SME-reviewed crosswalk pairs only; structural
  // edges carry catalog-declared link counts, which are catalog facts, not review
  // outcomes — the three figures stay separate (docs/specs/ui-honesty-captions.md §2).
  const crosswalk = data.edges.filter((e) => e.kind === "crosswalk");
  const structural = data.edges.filter((e) => e.kind === "structural");
  const verifiedPairs = crosswalk.reduce((sum, e) => sum + e.verified, 0);
  const candidatePairs = crosswalk.reduce((sum, e) => sum + (e.candidate || 0), 0);
  const structuralLinks = structural.reduce((sum, e) => sum + (e.pairs || 0), 0);
  $("#conn-count").textContent = `${data.nodes.length} frameworks · ${data.edges.length} documented connections · ${verifiedPairs} SME-verified pairs · ${candidatePairs} candidate pairs · ${structuralLinks} structural links`;
  renderConnLegend(data);
  renderConnGraph(data);
  renderConnEdgeTable(data);
  renderConnMatrix(data);
  renderConnDetail();
}

function renderConnLegend(data) {
  const wrap = $("#conn-legend");
  wrap.innerHTML = "";
  for (const [domain, label] of Object.entries(data.domains)) {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.innerHTML = "";
    const dot = document.createElement("span");
    dot.className = "conn-legend-dot";
    dot.style.background = DOMAIN_COLORS[domain] || DOMAIN_COLORS.other;
    chip.appendChild(dot);
    chip.appendChild(document.createTextNode(label));
    wrap.appendChild(chip);
  }
  const kinds = [
    { color: "#4f8ef7", text: "Curated crosswalk (verified pairs)", dashed: false },
    { color: "#f0a72e", text: "Curated crosswalk (candidate only)", dashed: true },
    { color: "#2fbf71", text: "Catalog-declared structural link", dashed: true },
  ];
  for (const kind of kinds) {
    const chip = document.createElement("span");
    chip.className = "chip";
    const line = document.createElement("span");
    line.className = "conn-legend-line";
    line.style.borderColor = kind.color;
    if (kind.dashed) line.style.borderStyle = "dashed";
    chip.appendChild(line);
    chip.appendChild(document.createTextNode(kind.text));
    wrap.appendChild(chip);
  }
}

function renderConnGraph(data) {
  const svg = $("#conn-svg");
  while (svg.firstChild) svg.removeChild(svg.firstChild);
  hideConnTooltip();
  const { positions, byDomain } = connLayout(data);
  const nodeByKey = new Map(data.nodes.map((n) => [n.key, n]));

  // Edges first so labels and nodes render on top of them. Quadratic Bezier
  // curves bow each edge sideways (source->target vector rotated 90 degrees) so
  // edges leaving the same cluster never overlap. A transparent wide "hit" path
  // carries the interaction events — thin strokes are otherwise hard to hover.
  for (const edge of data.edges) {
    const a = positions.get(edge.source);
    const b = positions.get(edge.target);
    if (!a || !b) continue;
    const key = `${edge.kind}:${edge.source}->${edge.target}`;
    const color = edgeColor(edge);
    const width = edge.kind === "structural" ? 2 : 1.5 + Math.sqrt(edge.pairs) * 1.4;
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const dist = Math.hypot(dx, dy) || 1;
    const bend = Math.min(60, dist * 0.18);
    const cx = (a.x + b.x) / 2 - (dy / dist) * bend;
    const cy = (a.y + b.y) / 2 + (dx / dist) * bend;
    const d = `M ${a.x.toFixed(1)} ${a.y.toFixed(1)} Q ${cx.toFixed(1)} ${cy.toFixed(1)} ${b.x.toFixed(1)} ${b.y.toFixed(1)}`;

    const path = svgEl("path", {
      d,
      fill: "none",
      stroke: color,
      "stroke-width": width.toFixed(1),
      class: "conn-edge",
      "data-edge": key,
    });
    if (edge.kind === "structural" || edge.verified === 0) path.setAttribute("stroke-dasharray", "7 5");

    const hit = svgEl("path", { d, fill: "none", class: "conn-edge-hit", "data-edge": key });
    hit.addEventListener("click", (event) => {
      event.stopPropagation();
      connSelection = { type: "edge", key };
      renderConnGraph(data);
      renderConnDetail();
    });
    hit.addEventListener("mouseenter", (event) => showConnTooltip([
      { text: `${nodeByKey.get(edge.source)?.name || edge.source} ↔ ${nodeByKey.get(edge.target)?.name || edge.target}`, strong: true },
      { text: edge.kind === "crosswalk" ? "Curated crosswalk — hand-checked control pairs" : "Structural link — declared by the catalogs themselves" },
      { text: `${edge.pairs} pairs · ${edge.verified} verified · ${edge.candidate} candidate` },
    ], event));
    hit.addEventListener("mousemove", moveConnTooltip);
    hit.addEventListener("mouseleave", hideConnTooltip);

    svg.appendChild(path);
    svg.appendChild(hit);
  }

  // Domain cluster labels — presentational grouping, stated as such in the hint.
  // Drawn after edges so crossing lines never obscure the text.
  for (const [domain] of byDomain) {
    const center = DOMAIN_CENTERS[domain] || DOMAIN_CENTERS.other;
    const label = svgEl("text", { x: center.x, y: Math.max(center.y - 150, 24), "text-anchor": "middle", class: "conn-domain-label" });
    label.textContent = data.domains[domain] || domain;
    svg.appendChild(label);
  }

  // Nodes.
  for (const node of data.nodes) {
    const pos = positions.get(node.key);
    if (!pos) continue;
    const radius = 12 + Math.sqrt(node.control_count) * 2.0;
    const color = DOMAIN_COLORS[node.domain] || DOMAIN_COLORS.other;
    const group = svgEl("g", { class: "conn-node", "data-node": node.key });

    const circle = svgEl("circle", { cx: pos.x, cy: pos.y, r: radius.toFixed(1), fill: color, "fill-opacity": 0.22, stroke: color, "stroke-width": 2 });
    if (node.scope_status !== "complete") circle.setAttribute("stroke-dasharray", "4 3");
    group.appendChild(circle);

    const countText = svgEl("text", { x: pos.x, y: pos.y + 4, "text-anchor": "middle", class: "conn-node-count" });
    countText.textContent = String(node.control_count);
    group.appendChild(countText);

    const nameLines = node.name.length > 26 ? [node.name.slice(0, 24) + "…", node.name.slice(24, 50)] : [node.name];
    nameLines.forEach((text, i) => {
      const label = svgEl("text", { x: pos.x, y: pos.y + radius + 15 + i * 13, "text-anchor": "middle", class: "conn-node-label" });
      label.textContent = text;
      group.appendChild(label);
    });

    group.addEventListener("mouseenter", (event) => showConnTooltip([
      { text: `${node.name} v${node.version}`, strong: true },
      { text: `${node.publisher} · ${node.control_count} ${pluralize(node.unit)}` },
      ...(node.scope_status !== "complete"
        ? [{ text: `Scope: ${node.scope_label || "partial scope"} — see Frameworks tab` }]
        : []),
    ], event));
    group.addEventListener("mousemove", moveConnTooltip);
    group.addEventListener("mouseleave", hideConnTooltip);

    group.addEventListener("click", (event) => {
      event.stopPropagation();
      connSelection = { type: "node", key: node.key };
      renderConnGraph(data);
      renderConnDetail();
    });
    svg.appendChild(group);
  }

  applyConnHighlight(data, positions);
}

// Click on empty canvas clears the selection. Attached once at module scope —
// renderConnGraph re-runs on every selection change and must not stack listeners.
$("#conn-svg").addEventListener("click", () => {
  if (!state.connections) return;
  connSelection = null;
  renderConnGraph(state.connections);
  renderConnDetail();
});

function applyConnHighlight(data, positions) {
  const svg = $("#conn-svg");
  const connectedNodes = new Set();
  if (connSelection && connSelection.type === "node") connectedNodes.add(connSelection.key);

  for (const line of $$(".conn-edge", svg)) {
    const key = line.getAttribute("data-edge");
    const [kind, pair] = [key.split(":")[0], key.slice(key.indexOf(":") + 1)];
    const [source, target] = pair.split("->");
    const active = connSelection
      ? (connSelection.type === "edge" && key === connSelection.key)
        || (connSelection.type === "node" && (source === connSelection.key || target === connSelection.key))
      : true;
    line.classList.toggle("dim", !active);
    if (active && connSelection && connSelection.type === "node") {
      connectedNodes.add(source);
      connectedNodes.add(target);
    }
  }
  for (const group of $$(".conn-node", svg)) {
    const key = group.getAttribute("data-node");
    const active = !connSelection || connSelection.type === "edge" || connectedNodes.has(key);
    group.classList.toggle("dim", !active);
  }
}

function renderConnDetail() {
  const body = $("#conn-detail-body");
  body.innerHTML = "";
  const data = state.connections;
  if (!data) return;

  if (!connSelection) {
    const hint = document.createElement("p");
    hint.className = "hint";
    hint.textContent = "Select a framework node or an edge to inspect it. Node size reflects control count; dashed rings mark partial-scope catalogs.";
    body.appendChild(hint);
    return;
  }

  if (connSelection.type === "node") {
    const node = data.nodes.find((n) => n.key === connSelection.key);
    if (!node) return;
    const name = document.createElement("h4");
    name.textContent = node.name;
    body.appendChild(name);
    const rows = [
      ["Version", `v${node.version}`],
      ["Publisher", node.publisher],
      ["Unit", pluralize(node.unit)],
      ["Controls", String(node.control_count)],
      ["Scope", node.scope_status === "complete" ? "Complete catalog" : `${node.scope_label || "Partial scope"} — ${node.scope_detail || "see Frameworks tab"}`],
    ];
    for (const [label, value] of rows) {
      const p = document.createElement("p");
      p.className = "meta";
      const strong = document.createElement("strong");
      strong.textContent = `${label}: `;
      p.appendChild(strong);
      p.appendChild(document.createTextNode(value));
      body.appendChild(p);
    }
    const soloBtn = document.createElement("button");
    soloBtn.type = "button";
    soloBtn.className = "btn small";
    soloBtn.textContent = "Show this framework in the Unified View";
    soloBtn.addEventListener("click", () => openUnifiedSingle(node.key));
    body.appendChild(soloBtn);
    const edges = data.edges.filter((e) => e.source === node.key || e.target === node.key);
    const edgeTitle = document.createElement("h4");
    edgeTitle.textContent = `Connections (${edges.length})`;
    body.appendChild(edgeTitle);
    if (!edges.length) {
      const none = document.createElement("p");
      none.className = "hint";
      none.textContent = "No documented cross-framework connections for this catalog yet.";
      body.appendChild(none);
    }
    for (const edge of edges) {
      const other = edge.source === node.key ? edge.target : edge.source;
      const p = document.createElement("p");
      p.className = "meta";
      p.textContent = `${edge.source === node.key ? "→" : "←"} ${fwName(other)}: ${edge.label}`;
      body.appendChild(p);
    }
    return;
  }

  const edge = data.edges.find((e) => `${e.kind}:${e.source}->${e.target}` === connSelection.key);
  if (!edge) return;
  const title = document.createElement("h4");
  title.textContent = `${fwName(edge.source)} ↔ ${fwName(edge.target)}`;
  body.appendChild(title);
  const kindP = document.createElement("p");
  kindP.className = "meta";
  kindP.textContent = edge.kind === "crosswalk" ? "Curated crosswalk (hand-checked control pairs)" : "Structural link declared by the catalogs themselves";
  body.appendChild(kindP);
  const countsP = document.createElement("p");
  countsP.className = "meta";
  countsP.textContent = `${edge.pairs} pairs · ${edge.verified} verified · ${edge.candidate} candidate`;
  body.appendChild(countsP);
  const relEntries = Object.entries(edge.relationships || {});
  if (relEntries.length) {
    const relTitle = document.createElement("h4");
    relTitle.textContent = "Relationship breakdown";
    body.appendChild(relTitle);
    for (const [rel, count] of relEntries) {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = `${data.relationship_labels[rel] || rel}: ${count}`;
      body.appendChild(chip);
    }
  }
  if (edge.kind === "crosswalk") {
    // Click-through: narrow the Unified View to exactly this framework pair so
    // its curated pairs are the whole story.
    const openBtn = document.createElement("button");
    openBtn.type = "button";
    openBtn.className = "btn small";
    openBtn.textContent = "Open curated pairs in Unified View";
    openBtn.addEventListener("click", () => openUnifiedFocus(edge.source, edge.target));
    body.appendChild(openBtn);
  } else {
    const note = document.createElement("p");
    note.className = "hint";
    note.textContent = "Structural links are catalog-declared parent/child relationships — there are no curated crosswalk pairs to open in the Unified View.";
    body.appendChild(note);
  }
}

// Node click-through: narrow the Unified View to a single column.
async function openUnifiedSingle(framework) {
  state.uniFocus = null;
  activateTab("unified");
  if (!state.unified) await loadUnified();
  if (!state.unified) return;
  const known = state.unified.columns.some((c) => c.framework === framework);
  if (!known) { toast(`No Unified View column for ${fwName(framework)}.`, "error"); return; }
  state.uniExcluded = new Set(state.unified.columns
    .filter((c) => c.framework !== framework)
    .map((c) => c.framework));
  renderUnified();
}

function renderConnEdgeTable(data) {
  const tbody = $("#conn-edge-table tbody");
  tbody.innerHTML = "";
  for (const edge of data.edges) {
    const tr = document.createElement("tr");
    tr.className = "clickable";
    tr.appendChild(cell(fwName(edge.source)));
    tr.appendChild(cell(fwName(edge.target)));
    tr.appendChild(cell(edge.kind === "crosswalk" ? "Curated crosswalk" : "Structural"));
    tr.appendChild(cell(String(edge.pairs)));
    tr.appendChild(cell(String(edge.verified)));
    tr.appendChild(cell(String(edge.candidate)));
    const relTd = cell(Object.entries(edge.relationships || {})
      .map(([rel, count]) => `${data.relationship_labels[rel] || rel}: ${count}`)
      .join(" · ") || "—");
    tr.appendChild(relTd);
    tr.addEventListener("click", () => {
      connSelection = { type: "edge", key: `${edge.kind}:${edge.source}->${edge.target}` };
      renderConnGraph(data);
      renderConnDetail();
      activateTab("connections");
    });
    tbody.appendChild(tr);
  }
}

// Framework x framework matrix: pair counts per cell, computed client-side from
// the same documented edges the map draws — no new endpoint, no invented data.
// Diagonal shows each catalog's own size; off-diagonal cells with curated pairs
// open that framework pair in the Unified View on click.
function renderConnMatrix(data) {
  const wrap = $("#conn-matrix");
  wrap.innerHTML = "";
  const keys = data.nodes.map((n) => n.key); // backend sorts nodes by key

  // Aggregate edges per unordered framework pair (an edge direction is arbitrary).
  const cellMap = new Map();
  for (const edge of data.edges) {
    const pairKey = [edge.source, edge.target].sort().join("|");
    let agg = cellMap.get(pairKey);
    if (!agg) {
      agg = { total: 0, verified: 0, candidate: 0, crosswalk: false, structural: false };
      cellMap.set(pairKey, agg);
    }
    agg.total += edge.pairs;
    agg.verified += edge.verified;
    agg.candidate += edge.candidate;
    if (edge.kind === "crosswalk") agg.crosswalk = true;
    else agg.structural = true;
  }

  const maxTotal = Math.max(1, ...[...cellMap.values()].map((c) => c.total));
  const combos = (keys.length * (keys.length - 1)) / 2;
  let connected = 0;
  for (const agg of cellMap.values()) if (agg.total > 0) connected += 1;
  $("#matrix-count").textContent = `${connected} of ${combos} framework pairs carry documented connections`;

  wrap.style.gridTemplateColumns = `minmax(88px, auto) repeat(${keys.length}, minmax(0, 1fr))`;

  const corner = document.createElement("div");
  corner.className = "matrix-cell matrix-corner";
  corner.textContent = "Framework";
  wrap.appendChild(corner);
  for (const key of keys) {
    const head = document.createElement("div");
    head.className = "matrix-cell matrix-head";
    head.textContent = fwShort(key);
    head.title = fwName(key);
    wrap.appendChild(head);
  }

  for (const rowKey of keys) {
    const rowNode = data.nodes.find((n) => n.key === rowKey);
    const rowLabel = document.createElement("div");
    rowLabel.className = "matrix-cell matrix-head matrix-rowhead";
    rowLabel.textContent = fwShort(rowKey);
    rowLabel.title = rowNode ? rowNode.name : fwName(rowKey);
    wrap.appendChild(rowLabel);

    for (const colKey of keys) {
      const cellEl = document.createElement("div");
      if (rowKey === colKey) {
        cellEl.className = "matrix-cell matrix-diag";
        cellEl.textContent = rowNode ? String(rowNode.control_count) : "—";
        cellEl.title = rowNode
          ? `${rowNode.name} — ${rowNode.control_count} ${pluralize(rowNode.unit)} in this catalog`
          : "";
        wrap.appendChild(cellEl);
        continue;
      }
      const pairKey = [rowKey, colKey].sort().join("|");
      const agg = cellMap.get(pairKey);
      if (!agg || !agg.total) {
        cellEl.className = "matrix-cell matrix-empty";
        cellEl.textContent = "·";
        wrap.appendChild(cellEl);
        continue;
      }

      const intensity = agg.total / maxTotal;
      cellEl.className = "matrix-cell matrix-pair" + (agg.crosswalk ? " clickable" : "");
      cellEl.style.background = `rgba(79, 142, 247, ${(0.10 + 0.55 * intensity).toFixed(3)})`;
      const num = document.createElement("span");
      num.className = "matrix-num";
      num.textContent = String(agg.total);
      cellEl.appendChild(num);
      if (agg.verified > 0) {
        const sub = document.createElement("span");
        sub.className = "matrix-sub";
        sub.textContent = `${agg.verified} verified`;
        cellEl.appendChild(sub);
      }
      const tipLines = [
        `${fwName(rowKey)} ↔ ${fwName(colKey)}`,
        `${agg.total} pairs · ${agg.verified} verified · ${agg.candidate} candidate`,
      ];
      if (agg.crosswalk && agg.structural) tipLines.push("Curated crosswalk + structural link");
      else if (agg.structural) tipLines.push("Structural link only — no curated crosswalk pairs");
      else tipLines.push("Click to open this pair in the Unified View");
      cellEl.title = tipLines.join("\n");
      if (agg.crosswalk) {
        cellEl.addEventListener("click", () => openUnifiedFocus(rowKey, colKey));
      }
      wrap.appendChild(cellEl);
    }
  }
}

// ---------------------------------------------------------------------------
// Evidence tab — infrastructure probes (docs/specs/evidence-probes.md §10)
// ---------------------------------------------------------------------------

// Mirrors engine KIND_PROBES: which probes apply to which target kind.
const EV_KIND_PROBES = {
  https: ["tls_expiry", "security_headers", "http_reachability"],
  host_ports: ["port_exposure"],
  path: ["backup_freshness"],
};

// Worst-status ranking for the per-target last-run chip (higher wins).
const EV_STATUS_RANK = { pass: 0, warn: 1, fail: 2, error: 3 };

// Trend point colors follow the badge status palette.
const EV_POINT_COLORS = { pass: "#2fbf71", warn: "#f0a72e", fail: "#e5484d", error: "#6b7690" };

// Y-axis label per probe for the trend chart.
const EV_TREND_LABELS = {
  tls_expiry: "Days left",
  security_headers: "Expected headers present",
  http_reachability: "Latency (ms)",
  port_exposure: "Declared ports matching",
  backup_freshness: "Age (hours)",
};

// Numeric observation extracted from a result's value payload — drives the
// trend chart. Returns null when the probe has no numeric field at this point.
function evNumeric(probeKey, value) {
  if (!value) return null;
  if (probeKey === "tls_expiry") return typeof value.days_left === "number" ? value.days_left : null;
  if (probeKey === "http_reachability") return typeof value.latency_ms === "number" ? value.latency_ms : null;
  if (probeKey === "backup_freshness") return typeof value.age_hours === "number" ? value.age_hours : null;
  if (probeKey === "security_headers") {
    const m = /^(\d+)\//.exec(String(value.score || ""));
    return m ? Number(m[1]) : null;
  }
  if (probeKey === "port_exposure") {
    const declared = Object.keys(value.ports || {}).length;
    const mismatched = (value.unexpected || []).length + (value.missing || []).length;
    return declared - mismatched;
  }
  return null;
}

let evPendingAttach = null; // result awaiting attach confirmation

async function loadEvidence() {
  try {
    const data = await api("/api/probes/targets");
    state.evTargets = data.targets;
    state.evProbes = data.probes;
    renderEvTargets();
    renderEvTrendSelectors();
    await loadEvRuns();
  } catch (err) {
    toast(err.message, "error");
  }
}

function evConfigSummary(t) {
  const cfg = t.config || {};
  if (t.kind === "https") return cfg.url || "";
  if (t.kind === "host_ports") {
    const parts = [cfg.host];
    if ((cfg.expect_open || []).length) parts.push(`open: ${cfg.expect_open.join(", ")}`);
    if ((cfg.expect_closed || []).length) parts.push(`closed: ${cfg.expect_closed.join(", ")}`);
    return parts.filter(Boolean).join(" · ");
  }
  let s = cfg.path || "";
  if (cfg.glob) s += ` (${cfg.glob})`;
  if (cfg.max_age_hours != null) s += ` ≤ ${cfg.max_age_hours} h`;
  return s;
}

function renderEvTargets() {
  const tbody = $("#ev-target-table tbody");
  tbody.innerHTML = "";
  if (!state.evTargets.length) {
    const tr = document.createElement("tr");
    const td = cell("No targets declared yet — add one above.");
    td.colSpan = 6;
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }
  for (const t of state.evTargets) {
    const tr = document.createElement("tr");
    tr.appendChild(cell(t.name));
    tr.appendChild(cell(t.kind));
    tr.appendChild(cell(evConfigSummary(t)));

    const enabledTd = document.createElement("td");
    const toggle = document.createElement("input");
    toggle.type = "checkbox";
    toggle.checked = t.enabled;
    toggle.addEventListener("change", async () => {
      try {
        await api(`/api/probes/targets/${t.id}`, { method: "PUT", body: { enabled: toggle.checked } });
        toast(toggle.checked ? `Target "${t.name}" enabled` : `Target "${t.name}" disabled`);
        await loadEvidence();
      } catch (err) {
        toggle.checked = !toggle.checked; // revert on failure
        toast(err.message, "error");
      }
    });
    enabledTd.appendChild(toggle);
    tr.appendChild(enabledTd);

    const lastTd = document.createElement("td");
    const worst = state.evLastRunByTarget[t.id];
    if (worst) lastTd.appendChild(badge(worst, worst));
    else lastTd.textContent = "—";
    tr.appendChild(lastTd);

    const actionsTd = document.createElement("td");
    const runBtn = document.createElement("button");
    runBtn.className = "btn small";
    runBtn.textContent = "Run";
    runBtn.addEventListener("click", () => runEvProbes(t.name, runBtn));
    actionsTd.appendChild(runBtn);
    const delBtn = document.createElement("button");
    delBtn.className = "btn small danger";
    delBtn.textContent = "Delete";
    delBtn.style.marginLeft = "6px";
    delBtn.addEventListener("click", async () => {
      if (!confirm(`Remove target "${t.name}"? Past results are kept as history.`)) return;
      try {
        await api(`/api/probes/targets/${t.id}`, { method: "DELETE" });
        toast("Target removed");
        await loadEvidence();
      } catch (err) {
        toast(err.message, "error");
      }
    });
    actionsTd.appendChild(delBtn);
    tr.appendChild(actionsTd);
    tbody.appendChild(tr);
  }
}

async function runEvProbes(targetName, btn) {
  // Disable the button that was actually clicked (falls back to Run all when
  // called programmatically), so a fast double-click can't fire two runs.
  await withBusy(btn || $("#ev-run-all"), async () => {
    try {
      const body = targetName ? { target: targetName } : {};
      const run = await api("/api/probes/run", { method: "POST", body });
      state.evLatestResults = run.results;
      // Merge per-target worst status from this run (newer data wins per target).
      const worst = {};
      for (const r of run.results) {
        if (!worst[r.target_id] || EV_STATUS_RANK[r.status] > EV_STATUS_RANK[worst[r.target_id]]) {
          worst[r.target_id] = r.status;
        }
      }
      state.evLastRunByTarget = { ...state.evLastRunByTarget, ...worst };
      const s = run.summary || {};
      toast(`Run #${run.run_id}: ${s.pass || 0} pass · ${s.warn || 0} warn · ${s.fail || 0} fail · ${s.error || 0} error`);
      renderEvTargets();
      renderEvResults(run.results);
      await loadEvRuns();
      if ($("#ev-trend-probe").value) loadEvTrend(); // refresh chart for current selection
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

function evFormatTime(iso) {
  return iso ? `${iso.replace("T", " ")} UTC` : "";
}

function renderEvResults(results) {
  const tbody = $("#ev-results-table tbody");
  tbody.innerHTML = "";
  $("#ev-results-hint").textContent = results.length
    ? `${results.length} observation(s) from the latest run`
    : "run the suite to populate";
  for (const r of results) {
    const tr = document.createElement("tr");
    const meta = state.evProbes[r.probe_key] || {};
    tr.appendChild(cell(meta.label || r.probe_key));
    const target = state.evTargets.find((t) => t.id === r.target_id);
    tr.appendChild(cell(target ? target.name : `#${r.target_id}`));
    const statusTd = document.createElement("td");
    statusTd.appendChild(badge(r.status, r.status));
    tr.appendChild(statusTd);
    tr.appendChild(cell(r.detail));
    tr.appendChild(cell(evFormatTime(r.observed_at)));

    const actionsTd = document.createElement("td");
    const attachBtn = document.createElement("button");
    attachBtn.className = "btn small";
    attachBtn.textContent = "Attach";
    attachBtn.addEventListener("click", () => openEvAttach(r));
    actionsTd.appendChild(attachBtn);
    tr.appendChild(actionsTd);
    tbody.appendChild(tr);
  }
}

function openEvAttach(result) {
  evPendingAttach = result;
  const meta = state.evProbes[result.probe_key] || {};
  const target = state.evTargets.find((t) => t.id === result.target_id);
  $("#ev-attach-context").textContent =
    `Result #${result.id} — ${meta.label || result.probe_key} on ` +
    `${target ? target.name : `#${result.target_id}`}: ${result.status} — ${result.detail}`;
  const select = $("#ev-attach-assessment");
  select.innerHTML = "";
  for (const a of state.assessments) {
    const opt = document.createElement("option");
    opt.value = a.id;
    opt.textContent = `${a.name} — ${a.framework_name}`;
    select.appendChild(opt);
  }
  $("#ev-attach-control").value = "";
  $("#ev-attach-panel").hidden = false;
  $("#ev-attach-panel").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function submitEvAttach(event) {
  event.preventDefault();
  if (!evPendingAttach) return;
  const assessmentId = Number($("#ev-attach-assessment").value);
  const controlId = $("#ev-attach-control").value.trim();
  if (!assessmentId || !controlId) {
    toast("Pick an assessment and enter a control ID", "error");
    return;
  }
  // The evPendingAttach guard alone doesn't stop a double-click mid-flight;
  // disable the button for the duration of the request.
  await withBusy(submitButton(event), async () => {
    try {
      const res = await api(`/api/probes/results/${evPendingAttach.id}/attach`, {
        method: "POST",
        body: { assessment_id: assessmentId, control_id: controlId },
      });
      toast(`Evidence attached to ${res.control_id} — status remains "${res.status}"`);
      $("#ev-attach-panel").hidden = true;
      evPendingAttach = null;
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

function renderEvTrendSelectors() {
  const targetSel = $("#ev-trend-target");
  const prevTarget = targetSel.value;
  targetSel.innerHTML = "";
  for (const t of state.evTargets) {
    const opt = document.createElement("option");
    opt.value = t.id;
    opt.textContent = `${t.name} (${t.kind})`;
    targetSel.appendChild(opt);
  }
  if (prevTarget && [...targetSel.options].some((o) => o.value === prevTarget)) {
    targetSel.value = prevTarget;
  }
  renderEvProbeOptions();
  loadEvTrend();
}

function renderEvProbeOptions() {
  const targetSel = $("#ev-trend-target");
  const probeSel = $("#ev-trend-probe");
  const prevProbe = probeSel.value;
  probeSel.innerHTML = "";
  const target = state.evTargets.find((t) => String(t.id) === targetSel.value);
  if (!target) return;
  for (const key of EV_KIND_PROBES[target.kind] || []) {
    const opt = document.createElement("option");
    opt.value = key;
    const meta = state.evProbes[key] || {};
    opt.textContent = meta.label || key;
    probeSel.appendChild(opt);
  }
  if ([...probeSel.options].some((o) => o.value === prevProbe)) probeSel.value = prevProbe;
}

async function loadEvTrend() {
  const targetId = $("#ev-trend-target").value;
  const probeKey = $("#ev-trend-probe").value;
  if (!targetId || !probeKey) {
    // Nothing chartable yet — no targets declared, or the selected target's kind
    // has no probes. Hide the canvas and show an honest note instead of a framed
    // blank chart (docs/specs/dashboard-chart-polish.md §6).
    if (charts["ev-trend-chart"]) { charts["ev-trend-chart"].destroy(); delete charts["ev-trend-chart"]; }
    $("#ev-trend-chart").hidden = true;
    const note = $("#ev-trend-empty");
    note.textContent = state.evTargets.length
      ? "No probes available for the selected target — pick another target."
      : "No probe targets declared yet — declare one above, then run the suite to record data points.";
    note.hidden = false;
    return;
  }
  let data;
  try {
    data = await api(
      `/api/probes/trends?target_id=${encodeURIComponent(targetId)}&probe_key=${encodeURIComponent(probeKey)}`
    );
  } catch (err) {
    toast(err.message, "error");
    return;
  }
  const points = data.points || [];
  // Zero observations: hide the canvas and show the honest empty note instead of
  // an empty framed chart (docs/specs/dashboard-chart-polish.md §6).
  if (!points.length) {
    if (charts["ev-trend-chart"]) { charts["ev-trend-chart"].destroy(); delete charts["ev-trend-chart"]; }
    $("#ev-trend-chart").hidden = true;
    $("#ev-trend-empty").hidden = false;
    return;
  }
  $("#ev-trend-chart").hidden = false;
  $("#ev-trend-empty").hidden = true;
  const labels = points.map((p) => evFormatTime(p.observed_at));
  const values = points.map((p) => evNumeric(probeKey, p.value));
  const colors = points.map((p) => EV_POINT_COLORS[p.status] || "#6b7690");
  makeChart("ev-trend-chart", {
    type: "line",
    data: {
      labels,
      datasets: [{
        label: EV_TREND_LABELS[probeKey] || probeKey,
        data: values,
        borderColor: "#4f8ef7",
        backgroundColor: "rgba(79,142,247,0.15)",
        pointBackgroundColor: colors,
        pointRadius: 4,
        tension: 0.25,
        spanGaps: true,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const p = points[ctx.dataIndex];
              return p ? `${EV_TREND_LABELS[probeKey] || probeKey}: ${ctx.parsed.y} (${p.status})` : "";
            },
          },
        },
      },
      scales: { y: { beginAtZero: true } },
    },
  });
}

async function loadEvRuns() {
  try {
    const data = await api("/api/probes/runs?limit=20");
    state.evRuns = data.runs;
    renderEvHistory();
  } catch (err) {
    toast(err.message, "error");
  }
}

function renderEvHistory() {
  const wrap = $("#ev-history");
  wrap.innerHTML = "";
  if (!state.evRuns.length) {
    wrap.appendChild(cell("No runs yet."));
    return;
  }
  for (const run of state.evRuns) {
    const div = document.createElement("div");
    div.className = "ev-run-row";
    const head = document.createElement("span");
    head.textContent = `#${run.id} · ${evFormatTime(run.started_at)} · by ${run.triggered_by} · ${run.result_count} result(s)`;
    div.appendChild(head);
    const chips = document.createElement("span");
    chips.className = "chip-row";
    const s = run.summary || {};
    for (const status of ["pass", "warn", "fail", "error"]) {
      if (!s[status]) continue;
      const chip = document.createElement("span");
      chip.className = `chip ${status === "pass" ? "ok" : status === "warn" ? "warn" : "bad"}`;
      chip.textContent = `${s[status]} ${status}`;
      chips.appendChild(chip);
    }
    div.appendChild(chips);
    wrap.appendChild(div);
  }
}

// Target-form kind toggle: show only the config fields for the selected kind.
function evSyncKindFields() {
  const kind = $("#ev-target-kind").value;
  const visible = {
    https: ["ev-field-url"],
    host_ports: ["ev-field-host", "ev-field-open", "ev-field-closed"],
    path: ["ev-field-path", "ev-field-glob", "ev-field-age"],
  }[kind] || [];
  for (const id of ["ev-field-url", "ev-field-host", "ev-field-open", "ev-field-closed", "ev-field-path", "ev-field-glob", "ev-field-age"]) {
    $("#" + id).hidden = !visible.includes(id);
  }
}

function evParsePorts(raw) {
  return String(raw || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
    .map(Number);
}

$("#ev-target-kind").addEventListener("change", evSyncKindFields);
evSyncKindFields();

$("#ev-target-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const kind = $("#ev-target-kind").value;
  const name = $("#ev-target-name").value.trim();
  if (!name) {
    toast("Target name is required", "error");
    return;
  }
  let config;
  if (kind === "https") {
    config = { url: $("#ev-cfg-url").value.trim() };
  } else if (kind === "host_ports") {
    config = {
      host: $("#ev-cfg-host").value.trim(),
      expect_open: evParsePorts($("#ev-cfg-open").value),
      expect_closed: evParsePorts($("#ev-cfg-closed").value),
    };
  } else {
    config = { path: $("#ev-cfg-path").value.trim(), max_age_hours: Number($("#ev-cfg-age").value) };
    const glob = $("#ev-cfg-glob").value.trim();
    if (glob) config.glob = glob;
  }
  withBusy(submitButton(event), async () => {
    try {
      await api("/api/probes/targets", { method: "POST", body: { name, kind, config, enabled: true } });
      toast(`Target "${name}" declared`);
      $("#ev-target-form").reset();
      evSyncKindFields();
      await loadEvidence();
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

$("#ev-run-all").addEventListener("click", (event) => runEvProbes(null, event.currentTarget));
$("#ev-attach-cancel").addEventListener("click", () => {
  $("#ev-attach-panel").hidden = true;
  evPendingAttach = null;
});
$("#ev-attach-form").addEventListener("submit", submitEvAttach);
$("#ev-trend-target").addEventListener("change", () => {
  renderEvProbeOptions();
  loadEvTrend();
});
$("#ev-trend-probe").addEventListener("change", loadEvTrend);
$("#ev-history-toggle").addEventListener("click", () => {
  const wrap = $("#ev-history");
  wrap.hidden = !wrap.hidden;
  $("#ev-history-toggle").textContent = wrap.hidden ? "Show" : "Hide";
});

// ---------------------------------------------------------------------------
// ServiceNow sync (demo Table API integration — spec docs/specs/servicenow-sync.md §10)
// ---------------------------------------------------------------------------

// Event action -> badge class. Mutations read green, conflicts amber, errors
// red, skips neutral — the same visual language as the rest of the dashboard.
const SN_ACTION_BADGES = {
  created: "pass", updated: "pass", imported: "pass",
  resolved_local: "verified", resolved_remote: "verified",
  conflict: "warn", skipped: "none", error: "fail",
};

// Summary counter order, matching sync.py _empty_summary().
const SN_SUMMARY_KEYS = ["created", "updated", "imported", "unchanged", "conflicts",
                         "resolved_local", "resolved_remote", "skipped", "errors"];

function snStat(label, value) {
  const span = document.createElement("span");
  span.className = "sn-stat";
  const b = document.createElement("b");
  b.textContent = String(value);
  span.appendChild(b);
  span.appendChild(document.createTextNode(` ${label}`));
  return span;
}

function renderSnStatus(status) {
  const chip = $("#sn-config-chip");
  if (status.configured) {
    chip.textContent = "configured";
    chip.className = "chip ok";
    $("#sn-base-url").textContent = `${status.base_url} · ${status.auth_mode} auth`;
  } else if (status.enabled) {
    chip.textContent = "enabled, no base URL";
    chip.className = "chip warn";
    $("#sn-base-url").textContent = "Set GRC_SN_BASE_URL (and credentials) to point at an instance.";
  } else {
    chip.textContent = "disabled";
    chip.className = "chip";
    $("#sn-base-url").textContent =
      "Off by default. Enable servicenow in config and set GRC_SN_* credentials — the rest of the dashboard needs none of it.";
  }

  const stats = $("#sn-stats");
  stats.innerHTML = "";
  stats.appendChild(snStat("risk mappings", status.mappings.risk));
  stats.appendChild(snStat("action mappings", status.mappings.action));
  stats.appendChild(snStat("open conflicts", status.open_conflicts));

  const runChip = $("#sn-run-chip");
  const meta = $("#sn-last-run-meta");
  const body = $("#sn-last-run");
  body.innerHTML = "";
  if (!status.last_run) {
    runChip.textContent = "no runs yet";
    runChip.className = "chip";
    meta.textContent = "Run a sync above to populate this card. Dry runs leave no trace — nothing is written.";
    return;
  }
  const run = status.last_run;
  runChip.textContent = run.status === "ok" ? "ok" : "failed";
  runChip.className = run.status === "ok" ? "chip ok" : "chip bad";
  meta.textContent = `#${run.id} · ${run.direction} · ${evFormatTime(run.started_at)}`;
  for (const key of SN_SUMMARY_KEYS) {
    body.appendChild(snStat(key, run.summary[key] || 0));
  }
}

async function loadServicenow() {
  try {
    renderSnStatus(await api("/api/servicenow/status"));
    await loadSnEvents();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadSnEvents() {
  try {
    const data = await api("/api/servicenow/events?limit=20");
    renderSnEvents(data.events);
  } catch (err) {
    toast(err.message, "error");
  }
}

function renderSnEvents(events) {
  const tbody = $("#sn-events-table tbody");
  tbody.innerHTML = "";
  $("#sn-events-hint").textContent = events.length
    ? `${events.length} most recent entr${events.length === 1 ? "y" : "ies"}`
    : "nothing logged yet";
  if (!events.length) {
    const tr = document.createElement("tr");
    const td = cell("No sync events yet — run a sync to populate the log.");
    td.colSpan = 5;
    tbody.appendChild(tr);
    return;
  }
  for (const e of events) {
    const tr = document.createElement("tr");
    if (e.action === "conflict") tr.className = "sn-conflict-row";
    tr.appendChild(cell(evFormatTime(e.run_started_at)));
    tr.appendChild(cell(e.entity_type));
    // Record identity: local row id when we know it, remote sys_id otherwise.
    const record = e.local_id != null && e.sys_id
      ? `#${e.local_id} → ${e.sys_id}`
      : (e.local_id != null ? `#${e.local_id}` : (e.sys_id || "—"));
    tr.appendChild(cell(record));
    const actionTd = document.createElement("td");
    actionTd.appendChild(badge(e.action, SN_ACTION_BADGES[e.action] || "none"));
    tr.appendChild(actionTd);
    tr.appendChild(cell(e.detail));
    tbody.appendChild(tr);
  }
}

async function runServicenowSync() {
  const btn = $("#sn-run");
  btn.disabled = true;
  btn.textContent = "Running…";
  try {
    const result = await api("/api/servicenow/sync", {
      method: "POST",
      body: { direction: $("#sn-direction").value, dry_run: $("#sn-dry-run").checked },
    });
    const summary = result.summary || {};
    if (result.status === "error") {
      toast(`Sync failed: ${summary.error || "see the sync log"}`, "error");
    } else {
      const parts = SN_SUMMARY_KEYS.filter((k) => summary[k]).map((k) => `${k} ${summary[k]}`);
      const mode = result.dry_run ? "dry run — nothing written" : result.direction;
      toast(`Sync complete (${mode})${parts.length ? ` — ${parts.join(", ")}` : " — no changes"}`);
    }
    await loadServicenow();
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Run sync";
  }
}

$("#sn-run").addEventListener("click", runServicenowSync);

// ---------------------------------------------------------------------------
// Audit trail (spec docs/specs/audit-trail.md §5)
// ---------------------------------------------------------------------------

// Entity-type vocabulary -> display labels. Unknown types render raw so a new
// backend entity never silently disappears from the log.
const AUDIT_ENTITY_LABELS = {
  assessment: "Assessment", control_state: "Control state", risk: "Risk",
  corrective_action: "Corrective action", vendor: "Vendor",
  vendor_response: "Vendor answer", probe_target: "Probe target",
};

function renderAuditEntries(entries) {
  const tbody = $("#audit-table tbody");
  tbody.innerHTML = "";
  $("#audit-hint").textContent = entries.length
    ? `${entries.length} most recent entr${entries.length === 1 ? "y" : "ies"}`
    : "nothing logged yet";
  for (const e of entries) {
    const tr = document.createElement("tr");
    tr.appendChild(cell(evFormatTime(e.created_at)));
    tr.appendChild(cell(AUDIT_ENTITY_LABELS[e.entity_type] || e.entity_type));
    const actionTd = document.createElement("td");
    // Capitalized display text; the CSS class stays lowercase (.badge.created etc).
    actionTd.appendChild(badge(e.action.charAt(0).toUpperCase() + e.action.slice(1), e.action));
    tr.appendChild(actionTd);
    tr.appendChild(cell(e.detail));
    tbody.appendChild(tr);
  }
}

async function loadAudit() {
  try {
    const data = await api("/api/audit?limit=50");
    renderAuditEntries(data.entries || []);
  } catch (err) {
    toast(err.message, "error");
  }
}

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------

boot().catch((err) => toast(`Startup failed: ${err.message}`, "error"));