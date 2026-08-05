/**
 * app.js — Journal Automation Engine SPA
 * Replaces the Streamlit app.py workflow in a stateless, Vercel-ready design.
 */

// ── State ─────────────────────────────────────────────────────────────────────
const state = {
  stage:          "upload",    // "upload" | "review" | "done"
  file:           null,        // File object (kept for re-upload on download)
  results:        [],          // analysis results from /analyze-docx
  issues:         [],
  queries:        [],
  docStats:       {},
  consistencyReport: {},
  checkboxStates: {},          // fix_id → boolean (accepted)
  correctedBytes: null,        // ArrayBuffer for corrected DOCX download
};

// ── Config ───────────────────────────────────────────────────────────────────
// Detect if running locally (Django dev server) or on Vercel
const API_BASE = window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1"
  ? ""       // Same-origin in dev
  : "";      // Same-origin on Vercel too — both served from same domain

const RULE_DESCRIPTIONS = {
  "SPELLING_UK":            "Sage India requires UK English spelling (e.g. 'colour' not 'color').",
  "SPACING_MULTIPLE":       "Multiple consecutive spaces between words are not permitted.",
  "BIASED_CHAIRMAN":        "Gender-neutral language required — 'chairperson' replaces 'chairman'.",
  "BIASED_PRONOUNS_HE_SHE": "Avoid gendered pronoun pairs — use singular 'they' instead.",
  "BIASED_PRONOUNS_HIS_HER":"Avoid gendered possessive pairs — use 'their' instead.",
  "PUNC_002":               "Only one space after a full stop is required.",
  "PERCENT_001":            "Use the '%' symbol instead of writing 'per cent' or 'percent'.",
  "LANG_SPELLING":          "Explicit spelling variant corrected to match the target language (UK/US).",
  "LANG_SPELLING_SUFFIX":   "Suffix-based spelling variant corrected: -ise/-ize or -yse/-yze ending.",
  "LANG_TYPO":              "Likely typographic error detected with high correction confidence.",
};

const CATEGORY_ICONS = {
  "Spelling":   "🔤", "Grammar":    "📝", "Typography": "📐",
  "Word Usage": "💬", "Punctuation":"⚙️", "Symbols":    "➕", "General":    "🔍",
};

const CAT_BADGE = {
  "Spelling": "badge-spelling", "Grammar": "badge-grammar",
  "Typography": "badge-typo", "Word Usage": "badge-worduse",
};

const SEV_BADGE = { "Error": "badge-error", "Warning": "badge-warning", "Info": "badge-info" };

const CAT_ORDER = ["Typography","Spelling","Grammar","Punctuation","Symbols","Word Usage","General"];

// ── DOM refs ──────────────────────────────────────────────────────────────────
const $ = id => document.getElementById(id);

const fileInput     = $("file-input");
const dropZone      = $("drop-zone");
const dzIcon        = $("dz-icon");
const dzLabel       = $("dz-label");
const fileNameDisp  = $("file-name-display");
const btnRun        = $("btn-run");
const btnReset      = $("btn-reset");
const btnApply      = $("btn-apply");
const loadingOverlay= $("loading-overlay");
const loadingLabel  = $("loading-label");
const loadingStep   = $("loading-step");

// ── Helpers ───────────────────────────────────────────────────────────────────
function esc(str) {
  return String(str ?? "")
    .replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;")
    .replace(/"/g,"&quot;");
}

function badge(text, cls) {
  return `<span class="badge ${cls}">${esc(text)}</span>`;
}

function ruleDesc(ruleId, fallback) {
  return RULE_DESCRIPTIONS[ruleId] || fallback || "";
}

function showLoading(label = "Analysing manuscript…", step = "Please wait") {
  loadingLabel.textContent = label;
  loadingStep.textContent  = step;
  loadingOverlay.style.display = "flex";
}
function hideLoading() { loadingOverlay.style.display = "none"; }

function showToast(msg, type = "success") {
  const t = document.createElement("div");
  t.className = `toast ${type}`;
  t.textContent = msg;
  $("toast-container").appendChild(t);
  setTimeout(() => t.remove(), 3800);
}

function showError(msg, detail = "") {
  const c = $("error-container");
  c.style.display = "block";
  c.innerHTML = `<div class="error-block">❌ <strong>${esc(msg)}</strong>${detail ? `<pre>${esc(detail)}</pre>` : ""}</div>`;
}
function clearError() { $("error-container").style.display = "none"; $("error-container").innerHTML = ""; }

// ── Stage banner ──────────────────────────────────────────────────────────────
function setStage(stage) {
  state.stage = stage;
  const icons = { done: "✅", active: "🔵", idle: "⬜" };
  const map = {
    upload: [1,0,0], review: [2,1,0], done: [2,2,1]
  };
  const [s1,s2,s3] = map[stage] || [1,0,0];
  const steps = [
    { el: $("s1"), v: s1, label: "1. Analyse" },
    { el: $("s2"), v: s2, label: "2. Review &amp; Confirm" },
    { el: $("s3"), v: s3, label: "3. Apply &amp; Download" },
  ];
  steps.forEach(({el, v, label}) => {
    el.className = "stage-step" + (v===1 ? " active" : v===2 ? " done" : "");
    el.innerHTML = (v===2 ? "✅" : v===1 ? "🔵" : "⬜") + " " + label;
  });

  $("stage-upload").style.display = stage === "upload" ? "block" : "none";
  $("stage-review").style.display = stage === "review" ? "block" : "none";
  $("stage-done"  ).style.display = stage === "done"   ? "block" : "none";
  btnReset.style.display = stage !== "upload" ? "inline-flex" : "none";
}

// ── Metrics ───────────────────────────────────────────────────────────────────
function renderMetrics(containerId, metrics) {
  const grid = $(containerId);
  grid.innerHTML = metrics.map(({label, value, cls}) =>
    `<div class="metric-card ${cls}">
      <div class="metric-value">${value}</div>
      <div class="metric-label">${label}</div>
    </div>`
  ).join("");
}

// ── Acceptance bar ────────────────────────────────────────────────────────────
function updateAcceptBar() {
  const autoFixes = state.results.filter(r => r.status === "Auto-fixed");
  const accepted  = autoFixes.filter(r => state.checkboxStates[r.fix_id] !== false);
  const pct = autoFixes.length ? Math.round(accepted.length / autoFixes.length * 100) : 100;

  $("accept-bar").style.width = pct + "%";
  $("accept-pct-label").textContent = `${pct}% of proposed fixes accepted`;
  $("apply-summary").textContent =
    `${accepted.length} fix(es) will be applied · ${autoFixes.length - accepted.length} rejected · ${state.issues.length} issue(s) flagged`;

  // Update metrics
  renderMetrics("metrics-grid", [
    { label: "Compliance Score",   value: (state.complianceScore ?? 100.0) + "%", cls: "metric-pass" },
    { label: "Paragraphs Scanned", value: state.docStats.total_paras ?? "—", cls: "metric-info" },
    { label: "Auto-Fix Proposals", value: autoFixes.length,                   cls: "metric-fixed" },
    { label: "Accepted",           value: accepted.length,                    cls: "metric-pass" },
    { label: "Issues Found",       value: state.issues.length,                cls: "metric-fail" },
  ]);

}

// ── Fix card rendering ────────────────────────────────────────────────────────
function renderFixCard(fix) {
  const catIcon    = CATEGORY_ICONS[fix.category] || "🔍";
  const catBadge   = CAT_BADGE[fix.category] || "badge-general";
  const sevBadge   = SEV_BADGE[fix.severity]  || "badge-warning";
  const reason     = ruleDesc(fix.rule_id, fix.message);
  const isAccepted = state.checkboxStates[fix.fix_id] !== false;

  return `
  <div class="fix-card" id="card-${esc(fix.fix_id)}">
    <div class="fix-card-badges">
      ${badge(fix.rule_id, "badge-rule")}
      ${badge(fix.category || "General", catBadge)}
      ${badge(fix.severity || "Warning", sevBadge)}
    </div>
    <div class="diff-label">Before (original text)</div>
    <div class="diff-before">${esc(fix.original || "(full paragraph)")}</div>
    <div class="diff-label">After (proposed fix)</div>
    <div class="diff-after">${esc(fix.corrected || "(see corrected doc)")}</div>
    <div class="diff-reason"><strong>Why:</strong> ${esc(reason)}</div>
    <div class="fix-card-footer">
      <label class="fix-checkbox">
        <input type="checkbox" id="chk-${esc(fix.fix_id)}"
          data-fix-id="${esc(fix.fix_id)}"
          ${isAccepted ? "checked" : ""}
          onchange="onFixCheckbox(this)" />
        <span>✅ Accept this fix</span>
      </label>
    </div>
  </div>`;
}

function onFixCheckbox(el) {
  state.checkboxStates[el.dataset.fixId] = el.checked;
  updateAcceptBar();
}
window.onFixCheckbox = onFixCheckbox;

function acceptCategory(cat, accept) {
  state.results
    .filter(r => r.status === "Auto-fixed" && (r.category || "General") === cat)
    .forEach(r => {
      state.checkboxStates[r.fix_id] = accept;
      const chk = $("chk-" + r.fix_id);
      if (chk) chk.checked = accept;
    });
  updateAcceptBar();
}
window.acceptCategory = acceptCategory;

function renderFixes() {
  const autoFixes = state.results.filter(r => r.status === "Auto-fixed");
  const container = $("fixes-container");

  $("cnt-fixes").textContent = autoFixes.length;
  $("tab-btn-fixes").querySelector("span").textContent = autoFixes.length;

  if (!autoFixes.length) {
    container.innerHTML = `<div style="padding:2rem;text-align:center;color:#4ade80;">
      ✅ No auto-fixes proposed — the manuscript is fully compliant on checked rules!</div>`;
    return;
  }

  const byCategory = {};
  autoFixes.forEach(r => {
    const cat = r.category || "General";
    (byCategory[cat] = byCategory[cat] || []).push(r);
  });

  const sortedCats = Object.keys(byCategory).sort(
    (a,b) => (CAT_ORDER.indexOf(a)+99) - (CAT_ORDER.indexOf(b)+99)
  );

  let html = `<div class="section-title">Review each proposed fix. All are <b>accepted</b> by default — uncheck to reject.
    <span class="count-chip">${autoFixes.length} fixes</span></div>`;

  sortedCats.forEach(cat => {
    const fixes = byCategory[cat];
    const icon  = CATEGORY_ICONS[cat] || "🔍";
    const acc   = fixes.filter(f => state.checkboxStates[f.fix_id] !== false).length;
    html += `
    <div class="cat-header">
      <span class="cat-header-left">${icon} ${esc(cat)}</span>
      <span style="display:flex;align-items:center;gap:0.75rem;">
        <span class="cat-header-right">${fixes.length} fix${fixes.length!==1?"es":""} &nbsp;·&nbsp; ${acc} accepted</span>
        <span class="cat-actions">
          <button class="btn btn-sm btn-accept" onclick="acceptCategory('${esc(cat)}', true)">✅ All</button>
          <button class="btn btn-sm btn-reject" onclick="acceptCategory('${esc(cat)}', false)">❌ All</button>
        </span>
      </span>
    </div>`;
    fixes.forEach(fix => { html += renderFixCard(fix); });
  });

  container.innerHTML = html;
}

// ── Issues rendering ──────────────────────────────────────────────────────────
function renderIssues() {
  const container = $("issues-container");
  $("cnt-issues").textContent = state.issues.length;

  if (!state.issues.length) {
    container.innerHTML = `<div style="padding:2rem;text-align:center;color:#4ade80;">✅ No structural or metadata issues found!</div>`;
    return;
  }

  const groups = [
    { key:"metadata",    label:"🏷️ Metadata Issues" },
    { key:"style_fail",  label:"❌ Style Rule Failures" },
    { key:"scientific",  label:"🔬 Figure & Table Issues" },
    { key:"reference",   label:"📚 Reference Issues" },
    { key:"consistency", label:"🌐 Consistency Issues" },
  ];

  let html = "";
  groups.forEach(({key, label}) => {
    const items = state.issues.filter(i => i.type === key);
    if (!items.length) return;
    html += `<div class="cat-header">
      <span class="cat-header-left">${label}</span>
      <span class="cat-header-right">${items.length} issue${items.length!==1?"s":""}</span>
    </div>`;
    items.forEach(item => {
      html += `<div class="issue-card ${esc(item.level)}">
        <span class="issue-icon">${item.icon}</span>
        <div class="issue-body">
          <h4>${esc(item.title)}</h4>
          <p>${esc(item.detail)}</p>
        </div>
      </div>`;
    });
  });

  container.innerHTML = html;
}

// ── Queries rendering ─────────────────────────────────────────────────────────
function renderQueries() {
  const container = $("queries-container");
  $("cnt-queries").textContent = state.queries.length;

  if (!state.queries.length) {
    container.innerHTML = `<div style="padding:2rem;text-align:center;color:#4ade80;">✅ No author queries needed.</div>`;
    return;
  }

  container.innerHTML = `<p style="font-size:0.8rem;color:#64748b;margin-bottom:0.75rem;">${state.queries.length} quer${state.queries.length!==1?"ies":"y"} to send to the author.</p>` +
    state.queries.map((q,i) =>
      `<div class="query-box">
        <span class="query-num">Q${i+1} · ${esc(q.category)}</span>
        <span class="query-text">${esc(q.text)}</span>
      </div>`
    ).join("");
}

// ── Full report table ─────────────────────────────────────────────────────────
function renderReport() {
  const rows = state.results.filter(r => r.status !== "Pass");
  if (!rows.length) {
    $("report-table-container").innerHTML = `<div style="padding:2rem;text-align:center;color:#4ade80;">✅ No rule violations found.</div>`;
    return;
  }
  let html = `<table class="report-table">
    <thead><tr>
      <th>Status</th><th>Rule</th><th>Category</th><th>Severity</th>
      <th>Original</th><th>Corrected</th><th>Reason</th>
    </tr></thead><tbody>`;

  rows.forEach(r => {
    const orig = r.original ? (r.original.slice(0,80) + (r.original.length>80?"…":"")) : "";
    const corr = r.corrected ? (r.corrected.slice(0,80)+(r.corrected.length>80?"…":"")) : "—";
    html += `<tr>
      <td>${esc(r.status)}</td>
      <td class="col-rule">${esc(r.rule_id)}</td>
      <td>${esc(r.category)}</td>
      <td>${esc(r.severity)}</td>
      <td class="col-original">${esc(orig)}</td>
      <td class="col-corrected">${esc(corr)}</td>
      <td class="col-msg">${esc(ruleDesc(r.rule_id, r.message).slice(0,120))}</td>
    </tr>`;
  });
  html += "</tbody></table>";
  $("report-table-container").innerHTML = html;

  // Issues table below
  if (state.issues.length) {
    html = `<div class="section-title" style="margin-top:1.5rem;">Structural &amp; Metadata Issues</div>
      <table class="report-table"><thead><tr><th>Level</th><th>Rule</th><th>Issue</th><th>Details</th></tr></thead><tbody>`;
    state.issues.forEach(i => {
      html += `<tr>
        <td>${esc(i.level)}</td>
        <td class="col-rule">${esc(i.rule)}</td>
        <td>${esc(i.title)}</td>
        <td class="col-msg">${esc(i.detail.slice(0,120))}</td>
      </tr>`;
    });
    html += "</tbody></table>";
    $("report-table-container").insertAdjacentHTML("beforeend", html);
  }
}

// ── Tab switching ─────────────────────────────────────────────────────────────
document.querySelectorAll(".tab-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    $(btn.dataset.tab).classList.add("active");
  });
});

// ── File input handling ───────────────────────────────────────────────────────
function setFile(file) {
  if (!file || !file.name.endsWith(".docx")) {
    showToast("Please upload a .docx file.", "error");
    return;
  }
  state.file = file;
  dropZone.classList.add("has-file");
  dzLabel.textContent = file.name;
  dzIcon.textContent  = "📄";
  fileNameDisp.textContent = `${file.name} (${(file.size/1024).toFixed(1)} KB)`;
  btnRun.disabled = false;
}

fileInput.addEventListener("change", e => { if (e.target.files[0]) setFile(e.target.files[0]); });

dropZone.addEventListener("dragover",  e => { e.preventDefault(); dropZone.classList.add("drag-over"); });
dropZone.addEventListener("dragleave", () => dropZone.classList.remove("drag-over"));
dropZone.addEventListener("drop",      e => {
  e.preventDefault(); dropZone.classList.remove("drag-over");
  if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]);
});

// ── Run Engine ────────────────────────────────────────────────────────────────
btnRun.addEventListener("click", async () => {
  if (!state.file) return;
  clearError();

  const lang      = $("select-lang").value;
  const config    = $("select-config").value;
  const geminiKey = $("gemini-key").value.trim();

  showLoading("Analysing manuscript…", "Uploading and parsing document…");

  const formData = new FormData();
  formData.append("file",            state.file);
  formData.append("target_language", lang);
  formData.append("config",          config);
  if (geminiKey) formData.append("gemini_api_key", geminiKey);

  try {
    const resp = await fetch(`${API_BASE}/analyze-docx`, {
      method: "POST",
      body:   formData,
    });

    const json = await resp.json();
    if (!resp.ok) {
      throw new Error(json.error || json.detail || `Server error ${resp.status}`);
    }

    // Populate state
    state.results           = json.results || [];
    state.issues            = json.issues  || [];
    state.queries           = json.queries || [];
    state.docStats          = json.doc_stats || {};
    state.consistencyReport = json.consistency_report || {};
    state.complianceScore   = json.compliance_score || 100.0;


    // Default all auto-fixes to accepted
    state.checkboxStates = {};
    state.results.forEach(r => {
      if (r.status === "Auto-fixed" && r.fix_id) {
        state.checkboxStates[r.fix_id] = true;
      }
    });

    setStage("review");
    renderFixes();
    renderIssues();
    renderQueries();
    renderReport();
    updateAcceptBar();
    showToast(`✅ Analysis complete — ${state.docStats.total_paras ?? "?"} paragraphs scanned.`);

  } catch (err) {
    showError("Error during analysis", err.message);
    showToast("Analysis failed. See error details.", "error");
  } finally {
    hideLoading();
  }
});

// ── Apply & Download ──────────────────────────────────────────────────────────
btnApply.addEventListener("click", async () => {
  clearError();

  const acceptedIds = state.results
    .filter(r => r.status === "Auto-fixed" && state.checkboxStates[r.fix_id] !== false && r.fix_id)
    .map(r => r.fix_id);

  const lang   = $("select-lang").value;
  const config = $("select-config").value;
  const geminiKey = $("gemini-key").value.trim();

  showLoading("Applying fixes…", "Re-processing document with your selections…");

  const formData = new FormData();
  formData.append("file",            state.file);
  formData.append("target_language", lang);
  formData.append("config",          config);
  formData.append("accepted_ids",    JSON.stringify(acceptedIds));
  if (geminiKey) formData.append("gemini_api_key", geminiKey);

  try {
    const resp = await fetch(`${API_BASE}/download`, {
      method: "POST",
      body:   formData,
    });

    if (!resp.ok) {
      const errJson = await resp.json().catch(() => ({}));
      throw new Error(errJson.error || `Server error ${resp.status}`);
    }

    // Store bytes for download
    state.correctedBytes = await resp.arrayBuffer();

    // Move to done stage
    const autoFixes = state.results.filter(r => r.status === "Auto-fixed");
    const accepted  = acceptedIds.length;
    const rejected  = autoFixes.length - accepted;

    setStage("done");
    $("done-msg").textContent = `Corrected manuscript ready! ${accepted} fix(es) applied.`;

    renderMetrics("done-metrics-grid", [
      { label:"Fixes Applied",  value: accepted,            cls:"metric-pass" },
      { label:"Fixes Rejected", value: rejected,            cls:"metric-warn" },
      { label:"Issues Flagged", value: state.issues.length, cls:"metric-info" },
      { label:"Author Queries", value: state.queries.length,cls:"metric-info" },
    ]);

    showToast(`✅ ${accepted} fix(es) applied. Download ready!`);

  } catch (err) {
    showError("Error while applying fixes", err.message);
    showToast("Download failed. See error details.", "error");
  } finally {
    hideLoading();
  }
});

// ── Download buttons ──────────────────────────────────────────────────────────
$("btn-dl-original").addEventListener("click", () => {
  if (!state.file) return;
  const url = URL.createObjectURL(state.file);
  triggerDownload(url, "Original_Manuscript.docx");
  URL.revokeObjectURL(url);
});

$("btn-dl-corrected").addEventListener("click", () => {
  if (!state.correctedBytes) { showToast("Corrected file not ready yet.", "error"); return; }
  const blob = new Blob([state.correctedBytes], {
    type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
  });
  const url = URL.createObjectURL(blob);
  triggerDownload(url, "Corrected_Manuscript.docx");
  URL.revokeObjectURL(url);
});

function triggerDownload(url, filename) {
  const a = document.createElement("a");
  a.href = url; a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}

// ── Reset ─────────────────────────────────────────────────────────────────────
btnReset.addEventListener("click", () => {
  state.stage = "upload"; state.file = null; state.results = [];
  state.issues = []; state.queries = []; state.docStats = {};
  state.checkboxStates = {}; state.correctedBytes = null;

  fileInput.value = "";
  dropZone.classList.remove("has-file");
  dzLabel.textContent = "Drop your .docx file here";
  dzIcon.textContent  = "📄";
  fileNameDisp.textContent = "";
  btnRun.disabled = true;
  clearError();
  setStage("upload");
});

// ── Boot ──────────────────────────────────────────────────────────────────────
setStage("upload");
