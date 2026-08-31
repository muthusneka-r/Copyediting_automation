import streamlit as st
import tempfile
import os
import json
import sys
import html as html_lib

sys.path.append(os.path.join(os.path.dirname(__file__), "src"))

from journal_engine.parser import DocxParser
from journal_engine.classifier import StructureClassifier
from journal_engine.metadata import MetadataValidator
from journal_engine.headings import HeadingDetector
from journal_engine.rules import RuleEngine
from journal_engine.scientific import ScientificValidator
from journal_engine.references import ReferenceValidator
from journal_engine.queries import QueryGenerator
from journal_engine.language import LanguageEngine

# ─────────────────────────────────────────────────────────────────────────────
# Page config
# ─────────────────────────────────────────────────────────────────────────────
st.set_page_config(page_title="Journal Automation Engine", layout="wide", page_icon="📚")

# ─────────────────────────────────────────────────────────────────────────────
# Comprehensive CSS
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500&display=swap');
html, body, [class*="css"] { font-family: 'Inter', sans-serif; }

/* ── Page background ── */
.stApp { background: #0a0f1e; }
[data-testid="stSidebar"] { background: #0d1428 !important; }

/* ── Header ── */
.main-header {
    background: linear-gradient(135deg, #0f172a 0%, #1e293b 50%, #0f3460 100%);
    padding: 2rem 2.5rem;
    border-radius: 16px;
    margin-bottom: 1.5rem;
    border: 1px solid rgba(99,179,237,0.2);
    box-shadow: 0 4px 30px rgba(0,0,0,0.4);
}
.main-header h1 { color: #f1f5f9; font-size: 1.9rem; font-weight: 800; margin: 0; letter-spacing: -0.02em; }
.main-header p  { color: #94a3b8; margin: 0.4rem 0 0; font-size: 0.92rem; }

/* ── Stage banner ── */
.stage-banner {
    display: flex; align-items: center; gap: 0.75rem;
    background: #0f172a; border: 1px solid rgba(99,179,237,0.15);
    border-radius: 10px; padding: 0.7rem 1.25rem;
    margin-bottom: 1.5rem; font-size: 0.85rem;
}
.stage-step         { color: #334155; font-weight: 500; }
.stage-step.active  { color: #60a5fa; font-weight: 700; }
.stage-step.done    { color: #4ade80; font-weight: 600; }
.stage-arrow        { color: #1e3a5f; font-size: 1rem; }

/* ── Metric cards ── */
.metrics-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 0.75rem; margin-bottom: 1.25rem; }
.metric-card {
    background: linear-gradient(160deg, #1e293b, #0f172a);
    border: 1px solid rgba(99,179,237,0.15);
    border-radius: 12px; padding: 1rem 1.1rem;
    text-align: center; transition: transform .2s, border-color .2s;
}
.metric-card:hover { transform: translateY(-2px); border-color: rgba(99,179,237,0.35); }
.metric-value { font-size: 2rem; font-weight: 800; line-height: 1; }
.metric-label { font-size: 0.72rem; color: #64748b; text-transform: uppercase; letter-spacing: .06em; margin-top: 0.3rem; }
.metric-pass  .metric-value { color: #4ade80; }
.metric-fixed .metric-value { color: #60a5fa; }
.metric-fail  .metric-value { color: #f87171; }
.metric-warn  .metric-value { color: #fbbf24; }
.metric-info  .metric-value { color: #a78bfa; }

/* ── Fix card ── */
.fix-card {
    background: #111827; border: 1px solid rgba(99,179,237,0.13);
    border-radius: 12px; padding: 1.1rem 1.3rem; margin-bottom: 0.8rem;
    transition: border-color .2s, box-shadow .2s;
}
.fix-card:hover { border-color: rgba(99,179,237,0.35); box-shadow: 0 2px 20px rgba(0,0,0,0.3); }

/* badges */
.badge {
    display: inline-block; font-size: 0.68rem; font-weight: 700;
    padding: 2px 9px; border-radius: 999px; margin-right: 4px;
    letter-spacing: 0.04em; text-transform: uppercase;
}
.badge-rule     { background: rgba(99,179,237,0.12); color: #93c5fd; }
.badge-error    { background: rgba(248,113,113,0.15); color: #fca5a5; }
.badge-warning  { background: rgba(251,191,36,0.13);  color: #fde68a; }
.badge-info     { background: rgba(167,139,250,0.15); color: #c4b5fd; }
.badge-spelling { background: rgba(52,211,153,0.12);  color: #6ee7b7; }
.badge-grammar  { background: rgba(251,191,36,0.12);  color: #fde68a; }
.badge-typo     { background: rgba(249,115,22,0.15);  color: #fdba74; }
.badge-worduse  { background: rgba(236,72,153,0.12);  color: #f9a8d4; }

/* diff blocks */
.diff-label { font-size: 0.68rem; color: #475569; font-weight: 600; text-transform: uppercase; letter-spacing: 0.07em; margin: 0.6rem 0 0.2rem; }
.diff-before {
    background: rgba(248,113,113,0.06); border-left: 3px solid #ef4444;
    padding: 0.45rem 0.8rem; border-radius: 0 6px 6px 0;
    font-family: 'JetBrains Mono', monospace; font-size: 0.83rem; color: #fca5a5;
    word-break: break-all; white-space: pre-wrap;
}
.diff-after {
    background: rgba(74,222,128,0.06); border-left: 3px solid #22c55e;
    padding: 0.45rem 0.8rem; border-radius: 0 6px 6px 0;
    font-family: 'JetBrains Mono', monospace; font-size: 0.83rem; color: #86efac;
    word-break: break-all; white-space: pre-wrap;
}
.diff-reason {
    margin-top: 0.5rem; font-size: 0.8rem; color: #94a3b8;
    border-top: 1px solid rgba(255,255,255,0.05); padding-top: 0.5rem;
}
.diff-reason strong { color: #cbd5e1; }

/* ── Error/Issue cards ── */
.issue-card {
    background: #111827; border-radius: 10px; padding: 0.9rem 1.1rem;
    margin-bottom: 0.6rem; display: flex; gap: 0.9rem; align-items: flex-start;
    border-left: 3px solid transparent; transition: border-color .2s;
}
.issue-card.error   { border-left-color: #ef4444; }
.issue-card.warning { border-left-color: #f59e0b; }
.issue-card.info    { border-left-color: #818cf8; }
.issue-icon { font-size: 1.1rem; flex-shrink: 0; margin-top: 1px; }
.issue-body h4 { margin: 0 0 0.15rem; font-size: 0.88rem; font-weight: 600; color: #e2e8f0; }
.issue-body p  { margin: 0; font-size: 0.8rem; color: #94a3b8; line-height: 1.4; }
.issue-body code { background: rgba(255,255,255,0.06); padding: 1px 5px; border-radius: 3px; font-family: 'JetBrains Mono', monospace; font-size: 0.78rem; color: #c4b5fd; }

/* ── Category header ── */
.cat-header {
    display: flex; align-items: center; justify-content: space-between;
    background: linear-gradient(90deg, rgba(99,179,237,0.07), transparent);
    border-left: 3px solid #3b82f6; padding: 0.55rem 1rem;
    border-radius: 0 8px 8px 0; margin: 1.25rem 0 0.6rem;
}
.cat-header-left  { font-weight: 700; color: #e2e8f0; font-size: 0.92rem; }
.cat-header-right { font-size: 0.75rem; color: #64748b; }

/* ── Report summary table ── */
.report-table { width: 100%; border-collapse: collapse; font-size: 0.83rem; }
.report-table th {
    background: #1e293b; color: #94a3b8; font-size: 0.72rem;
    font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em;
    padding: 0.55rem 0.9rem; text-align: left; border-bottom: 1px solid rgba(255,255,255,0.05);
}
.report-table td { padding: 0.5rem 0.9rem; color: #cbd5e1; border-bottom: 1px solid rgba(255,255,255,0.04); vertical-align: top; }
.report-table tr:hover td { background: rgba(99,179,237,0.04); }
.report-table .col-original { color: #fca5a5; font-family: 'JetBrains Mono', monospace; font-size: 0.78rem; }
.report-table .col-corrected { color: #86efac; font-family: 'JetBrains Mono', monospace; font-size: 0.78rem; }
.report-table .col-rule { color: #93c5fd; font-family: 'JetBrains Mono', monospace; font-size: 0.75rem; }
.report-table .col-msg { color: #94a3b8; }

/* ── Apply button ── */
.stButton > button[kind="primary"] {
    background: linear-gradient(135deg, #3b82f6, #1d4ed8) !important;
    border: none !important; border-radius: 10px !important;
    font-weight: 700 !important; letter-spacing: 0.02em !important;
    padding: 0.7rem 2rem !important; transition: all .2s !important;
    box-shadow: 0 4px 15px rgba(59,130,246,0.25) !important;
}
.stButton > button[kind="primary"]:hover {
    transform: translateY(-2px) !important;
    box-shadow: 0 8px 25px rgba(59,130,246,0.45) !important;
}

/* ── Query box ── */
.query-box {
    background: #0f172a; border: 1px solid rgba(167,139,250,0.2);
    border-radius: 10px; padding: 0.9rem 1.1rem; margin-bottom: 0.6rem;
    display: flex; gap: 0.8rem; align-items: flex-start;
}
.query-num {
    background: rgba(167,139,250,0.15); color: #c4b5fd; font-weight: 700;
    font-size: 0.75rem; border-radius: 6px; padding: 2px 8px; flex-shrink: 0; margin-top: 1px;
}
.query-text { font-size: 0.85rem; color: #cbd5e1; line-height: 1.5; }

/* ── Section subtitle ── */
.section-title { font-size: 1.05rem; font-weight: 700; color: #e2e8f0; margin: 0.5rem 0 1rem; display: flex; align-items: center; gap: 0.5rem; }
.section-title .count-chip {
    font-size: 0.72rem; font-weight: 600; padding: 2px 8px; border-radius: 999px;
    background: rgba(99,179,237,0.15); color: #93c5fd;
}

/* ── Progress bar ── */
.accept-bar-wrap { background: #1e293b; border-radius: 999px; height: 6px; margin: 0.6rem 0 0; overflow: hidden; }
.accept-bar-fill { height: 100%; background: linear-gradient(90deg, #22c55e, #4ade80); border-radius: 999px; transition: width .4s; }
</style>
""", unsafe_allow_html=True)

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────
RULE_DESCRIPTIONS = {
    "SPELLING_UK":            "Sage India requires UK English spelling (e.g. 'colour' not 'color').",
    "SPACING_MULTIPLE":       "Multiple consecutive spaces between words are not permitted.",
    "BIASED_CHAIRMAN":        "Gender-neutral language required — 'chairperson' replaces 'chairman'.",
    "BIASED_PRONOUNS_HE_SHE": "Avoid gendered pronoun pairs — use singular 'they' instead.",
    "BIASED_PRONOUNS_HIS_HER":"Avoid gendered possessive pairs — use 'their' instead.",
    "PUNC_002":               "Only one space after a full stop is required.",
    "PERCENT_001":            "Use the '%' symbol instead of writing 'per cent' or 'percent'.",
    "LANG_SPELLING":          "Explicit spelling variant corrected to match the target language (UK/US) using the style-guide word list.",
    "LANG_SPELLING_SUFFIX":   "Suffix-based spelling variant corrected: -ise/-ize or -yse/-yze ending matched against the target language rule.",
    "LANG_TYPO":              "Likely typographic error detected (not a UK/US variant). The suggested correction has high confidence.",
}

CATEGORY_ICONS = {
    "Spelling":     "🔤",
    "Grammar":      "📝",
    "Typography":   "📐",
    "Word Usage":   "💬",
    "Punctuation":  "⚙️",
    "Symbols":      "➕",
    "General":      "🔍",
}

SEVERITY_BADGE = {
    "Error":   "badge-error",
    "Warning": "badge-warning",
    "Info":    "badge-info",
}


def badge(text: str, cls: str) -> str:
    return f'<span class="badge {cls}">{html_lib.escape(text)}</span>'


def rule_description(rule_id: str, default_msg: str) -> str:
    return RULE_DESCRIPTIONS.get(rule_id, default_msg)


def render_stage_banner(stage: str):
    s = {"analyze": (0, 1, 2), "review": (2, 0, 2), "done": (2, 2, 0)}
    state = s.get(stage, (0, 1, 2))
    icons  = ["⬜", "🔵", "✅"]
    labels = ["1. Analyse", "2. Review &amp; Confirm", "3. Apply &amp; Download"]
    cls    = ["stage-step", "stage-step active", "stage-step done"]
    parts  = []
    for i, (lbl, st_idx) in enumerate(zip(labels, state)):
        parts.append(f'<span class="{cls[st_idx]}">{icons[st_idx]} {lbl}</span>')
        if i < 2:
            parts.append('<span class="stage-arrow">→</span>')
    st.markdown(f'<div class="stage-banner">{"".join(parts)}</div>', unsafe_allow_html=True)


def render_metrics(metrics: dict):
    """Render a row of metric cards."""
    cols = st.columns(len(metrics))
    for col, (label, (value, cls)) in zip(cols, metrics.items()):
        col.markdown(
            f'<div class="metric-card {cls}">'
            f'<div class="metric-value">{value}</div>'
            f'<div class="metric-label">{label}</div>'
            f'</div>',
            unsafe_allow_html=True
        )


def render_fix_card(fix, chk_states: dict) -> dict:
    """Render a single fix diff card with checkbox. Returns updated chk_states."""
    cat_icon = CATEGORY_ICONS.get(fix.category, "🔍")
    sev_cls  = SEVERITY_BADGE.get(fix.severity, "badge-warning")
    cat_badge_cls = {
        "Spelling": "badge-spelling", "Grammar": "badge-grammar",
        "Typography": "badge-typo", "Word Usage": "badge-worduse",
    }.get(fix.category, "badge-info")

    reason = rule_description(fix.rule_id, fix.message)

    # Highlight changed word in context (bold the diff word)
    orig_display = html_lib.escape(fix.original or "(full paragraph)")
    corr_display = html_lib.escape(fix.corrected or "(see corrected doc)")

    st.markdown(f"""
    <div class="fix-card">
        {badge(fix.rule_id, "badge-rule")}
        {badge(fix.category or "General", cat_badge_cls)}
        {badge(fix.severity or "Warning", sev_cls)}
        <div class="diff-label">Before (original text)</div>
        <div class="diff-before">{orig_display}</div>
        <div class="diff-label">After (proposed fix)</div>
        <div class="diff-after">{corr_display}</div>
        <div class="diff-reason">
            <strong>Why:</strong> {html_lib.escape(reason)}
        </div>
    </div>
    """, unsafe_allow_html=True)

    current_val = chk_states.get(fix.fix_id, True)
    new_val = st.checkbox("✅ Accept this fix", value=current_val, key=f"chk_{fix.fix_id}")
    chk_states[fix.fix_id] = new_val
    return chk_states


def render_category_block(cat: str, fixes: list, chk_states: dict) -> dict:
    """Render all fix cards for a category with Accept/Reject All controls."""
    cat_icon = CATEGORY_ICONS.get(cat, "🔍")
    accepted_in_cat = sum(1 for f in fixes if chk_states.get(f.fix_id, True))

    st.markdown(f"""
    <div class="cat-header">
        <span class="cat-header-left">{cat_icon} {html_lib.escape(cat)}</span>
        <span class="cat-header-right">{len(fixes)} fix{'es' if len(fixes) != 1 else ''} &nbsp;·&nbsp; {accepted_in_cat} accepted</span>
    </div>
    """, unsafe_allow_html=True)

    col_a, col_b, _ = st.columns([1.2, 1.2, 7])
    if col_a.button(f"✅ Accept All", key=f"acc_all_{cat}"):
        for f in fixes:
            chk_states[f.fix_id] = True
        st.rerun()
    if col_b.button(f"❌ Reject All", key=f"rej_all_{cat}"):
        for f in fixes:
            chk_states[f.fix_id] = False
        st.rerun()

    for fix in fixes:
        chk_states = render_fix_card(fix, chk_states)

    return chk_states


def render_issue_card(icon: str, title: str, detail: str, level: str = "warning"):
    st.markdown(f"""
    <div class="issue-card {level}">
        <span class="issue-icon">{icon}</span>
        <div class="issue-body">
            <h4>{html_lib.escape(title)}</h4>
            <p>{html_lib.escape(detail)}</p>
        </div>
    </div>
    """, unsafe_allow_html=True)


def render_query_box(num: int, text: str):
    st.markdown(f"""
    <div class="query-box">
        <span class="query-num">Q{num}</span>
        <span class="query-text">{html_lib.escape(text)}</span>
    </div>
    """, unsafe_allow_html=True)


def render_report_table(rows: list, columns: list):
    """Render a styled HTML table with class annotations per column."""
    if not rows:
        return
    header = "".join(f"<th>{c['label']}</th>" for c in columns)
    body = ""
    for row in rows:
        cells = ""
        for c in columns:
            val = html_lib.escape(str(row.get(c["key"], "")))
            cells += f'<td class="{c.get("cls","")}">{val}</td>'
        body += f"<tr>{cells}</tr>"
    st.markdown(
        f'<table class="report-table"><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table>',
        unsafe_allow_html=True
    )


# ─────────────────────────────────────────────────────────────────────────────
# Sidebar
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("""
<div class="main-header">
    <h1>📚 AI-Powered Journal Style Automation Engine</h1>
    <p>Upload a DOCX manuscript to validate and correct it against the Sage India Journal Style Guide.</p>
</div>
""", unsafe_allow_html=True)

st.sidebar.header("⚙️ Configuration")
uploaded_file    = st.sidebar.file_uploader("Upload Manuscript (.docx)", type=["docx"])
selected_config  = st.sidebar.selectbox("Rule Configuration", ["sage_india.json"])
selected_language = st.sidebar.selectbox("Target Language", ["Auto-Detect", "UK", "US"])

st.sidebar.header("✨ AI Verification (Optional)")
gemini_api_key = st.sidebar.text_input("Gemini API Key", type="password", help="Enter a Gemini API key (free tier works!) to enable advanced grammar, flow, and style checking. Processing will be batched to respect free tier rate limits.")

if st.sidebar.button("🔄 Reset / Upload New File"):
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    st.rerun()

# Help expander in sidebar
with st.sidebar.expander("ℹ️ How it works"):
    st.markdown("""
    1. **Upload** your `.docx` manuscript
    2. **Analyse** — engine runs a dry scan, collecting all issues
    3. **Review** — inspect every proposed fix, accept or reject individually
    4. **Apply** — only accepted fixes are written to the document
    5. **Download** — get your corrected manuscript
    """)

# ─────────────────────────────────────────────────────────────────────────────
# STAGE 1 — ANALYSE
# ─────────────────────────────────────────────────────────────────────────────
if uploaded_file is not None and "stage" not in st.session_state:
    render_stage_banner("analyze")

    st.markdown("""
    <div class="section-title">
        Ready to analyse <span class="count-chip">Step 1 of 3</span>
    </div>
    """, unsafe_allow_html=True)
    st.caption(f"File: **{uploaded_file.name}** · Config: **{selected_config}** · Language: **{selected_language}**")

    if st.button("🔍 Run Engine (Dry Run)", type="primary", use_container_width=True):
        progress_bar = st.progress(0, text="Parsing manuscript...")
        status_area  = st.empty()
        all_issues   = []  # unified issue list across all validators

        try:
            # Create a local tmp directory to prevent Windows temp-cleanup from deleting files between reruns
            local_tmp_dir = os.path.join(os.getcwd(), "workspace_tmp")
            os.makedirs(local_tmp_dir, exist_ok=True)
            
            with tempfile.NamedTemporaryFile(delete=False, suffix=".docx", dir=local_tmp_dir) as tmp:
                tmp.write(uploaded_file.read())
                tmp_path = tmp.name

            config_path    = os.path.join("configs", selected_config)
            lang_config_dir = os.path.join("configs", "language")

            # 1. Parse
            status_area.info("📄 Parsing document structure...")
            progress_bar.progress(10, text="Parsing...")
            parser = DocxParser(tmp_path)
            dom    = parser.parse()

            total_paras = len(dom.raw_paragraphs)
            table_paras = len([p for p in dom.raw_paragraphs if p.source.startswith("table:")])

            # 2. Classify
            status_area.info("🗂️ Classifying document sections...")
            progress_bar.progress(22, text="Classifying sections...")
            classifier = StructureClassifier()
            dom        = classifier.classify(dom)

            # 3. Metadata
            status_area.info("🏷️ Validating metadata (title, authors, abstract, keywords)...")
            progress_bar.progress(35, text="Validating metadata...")
            meta_val = MetadataValidator()
            dom.front_matter, meta_errors = meta_val.validate(dom.front_matter)

            # Translate meta errors → structured issues
            for e in meta_errors:
                if e == "MISSING_ABSTRACT":
                    all_issues.append({"type": "metadata", "level": "error",
                        "icon": "📋", "title": "Missing Abstract",
                        "detail": "No abstract was found. Sage India requires an abstract of 50–60 words.",
                        "rule": "META_ABSTRACT"})
                elif e == "MISSING_AFFILIATION":
                    all_issues.append({"type": "metadata", "level": "error",
                        "icon": "🏛️", "title": "Missing Author Affiliation",
                        "detail": "Author affiliation details are absent from the manuscript.",
                        "rule": "META_AFFILIATION"})
                elif e == "MISSING_KEYWORDS":
                    all_issues.append({"type": "metadata", "level": "error",
                        "icon": "🔑", "title": "Missing Keywords",
                        "detail": "No keywords provided. Sage India requires 4–8 keywords.",
                        "rule": "META_KEYWORDS"})
                elif e.startswith("KEYWORD_COUNT:"):
                    count = int(e.split(":")[1])
                    direction = "too many" if count > 8 else "too few"
                    all_issues.append({"type": "metadata", "level": "warning",
                        "icon": "🔑", "title": f"Keyword Count ({count}) Out of Range",
                        "detail": f"Found {count} keywords. Sage India requires 4–8. There are {direction}.",
                        "rule": "META_KEYWORDS_COUNT"})
                elif e.startswith("ABSTRACT_WORD_COUNT:"):
                    count = e.split(":")[1]
                    all_issues.append({"type": "metadata", "level": "warning",
                        "icon": "📋", "title": f"Abstract Word Count ({count}) Out of Range",
                        "detail": f"Abstract has {count} words. The recommended range is 50–60 words.",
                        "rule": "META_ABSTRACT_COUNT"})
                else:
                    all_issues.append({"type": "metadata", "level": "info",
                        "icon": "ℹ️", "title": "Metadata Note",
                        "detail": e, "rule": "META_OTHER"})

            # 4. Headings
            status_area.info("📑 Detecting heading structure...")
            progress_bar.progress(45, text="Detecting headings...")
            heading_det = HeadingDetector()
            heading_det.detect_headings(dom)

            # 5. Language Engine — DRY RUN
            status_area.info("🔤 Running language engine (spelling, grammar, & AI)...")
            progress_bar.progress(58, text="Language & AI analysis...")
            from journal_engine.core.rules_db import ProfileDB
            profile_data = ProfileDB.load_profile(selected_config)
            lang_engine = LanguageEngine(
                target_language="uk" if selected_language == "Auto-Detect" else selected_language.lower(),
                config_dir=lang_config_dir,
                gemini_api_key=gemini_api_key,
                profile=profile_data
            )
            dom, lang_results, consistency_report = lang_engine.process_document(dom, dry_run=True)

            # 6. Rule Engine — DRY RUN
            status_area.info("📏 Running style rules engine...")
            progress_bar.progress(72, text="Style rules check...")
            engine       = RuleEngine(config_path)
            rule_results = engine.validate_document(dom, dry_run=True)

            all_results = rule_results + lang_results

            # Collect fail items as structured issues
            for r in all_results:
                if r.status == "Fail":
                    all_issues.append({"type": "style_fail", "level": "error",
                        "icon": "❌", "title": f"Rule Failed: {r.rule_id}",
                        "detail": r.message + (f'\n  Original: "{r.original}"' if r.original else ""),
                        "rule": r.rule_id})

            # 7. Scientific Validation
            status_area.info("🔬 Validating figures & tables...")
            progress_bar.progress(83, text="Scientific validation...")
            sci_val   = ScientificValidator()
            sci_errors = sci_val.validate(dom)
            for e in sci_errors:
                all_issues.append({"type": "scientific", "level": "warning",
                    "icon": "🔬", "title": "Figure/Table Issue", "detail": e, "rule": "SCI"})

            # 8. Reference Validation
            status_area.info("📚 Validating references...")
            progress_bar.progress(90, text="Reference validation...")
            ref_val    = ReferenceValidator()
            ref_errors = ref_val.validate(dom)
            for e in ref_errors:
                all_issues.append({"type": "reference", "level": "warning",
                    "icon": "📚", "title": "Reference Issue", "detail": e, "rule": "REF"})

            # 9. Language consistency
            if consistency_report.get("is_mixed"):
                uk = consistency_report["uk_count"]
                us = consistency_report["us_count"]
                rec = consistency_report["recommended_target"]
                all_issues.append({"type": "consistency", "level": "warning",
                    "icon": "🌐", "title": "Mixed UK/US Spelling Detected",
                    "detail": f"Found {uk} UK-style and {us} US-style words. Recommend converting to {rec} English.",
                    "rule": "LANG_CONSISTENCY"})

            # 10. Queries
            status_area.info("✍️ Generating author queries...")
            progress_bar.progress(97, text="Generating queries...")
            queries = []
            q_gen   = QueryGenerator()
            for e in meta_errors:
                if e == "MISSING_ABSTRACT":
                    queries.append(("Abstract", "Please provide an abstract of 50–60 words for this article."))
                elif e == "MISSING_AFFILIATION":
                    queries.append(("Affiliation", q_gen.generate_query("missing_affiliations", author_name="xxxxx")))
                elif e == "MISSING_KEYWORDS":
                    queries.append(("Keywords", q_gen.generate_query("missing_keywords")))
                elif e.startswith("KEYWORD_COUNT:"):
                    count = int(e.split(":")[1])
                    if count > 8:
                        queries.append(("Keywords", q_gen.generate_query("too_many_keywords", count=count - 8)))
                elif e.startswith("ABSTRACT_WORD_COUNT:"):
                    count = e.split(":")[1]
                    queries.append(("Abstract", f"The abstract word count ({count}) is outside the recommended range of 50–60 words. Please revise."))
            if consistency_report.get("is_mixed"):
                queries.append(("Language", f"Mixed spelling detected ({consistency_report['uk_count']} UK / {consistency_report['us_count']} US words). Please standardise to {consistency_report['recommended_target']} English throughout."))

            progress_bar.progress(100, text="Analysis complete!")
            status_area.success(f"✅ Analysis complete — {len(dom.raw_paragraphs)} paragraphs scanned ({table_paras} table cells).")

            # Persist all state
            st.session_state.update({
                "stage": "review",
                "all_results": all_results,
                "all_issues": all_issues,
                "dom": dom,
                "parser": parser,
                "lang_engine": lang_engine,
                "rule_engine": engine,
                "tmp_path": tmp_path,
                "queries": queries,
                "consistency_report": consistency_report,
                "doc_stats": {"total_paras": total_paras, "table_paras": table_paras},
                "checkbox_states": {
                    r.fix_id: True for r in all_results
                    if r.status == "Auto-fixed" and r.fix_id
                },
            })
            st.rerun()

        except Exception as e:
            st.error(f"❌ Error during processing: {e}")
            import traceback
            st.code(traceback.format_exc(), language="python")


# ─────────────────────────────────────────────────────────────────────────────
# STAGE 2 — REVIEW & CONFIRM
# ─────────────────────────────────────────────────────────────────────────────
elif st.session_state.get("stage") == "review":
    render_stage_banner("review")

    all_results     = st.session_state["all_results"]
    all_issues      = st.session_state["all_issues"]
    queries         = st.session_state["queries"]
    chk_states      = st.session_state["checkbox_states"]
    doc_stats       = st.session_state.get("doc_stats", {})

    auto_fixes  = [r for r in all_results if r.status == "Auto-fixed"]
    fail_items  = [r for r in all_results if r.status == "Fail"]

    accepted_n  = sum(1 for r in auto_fixes if chk_states.get(r.fix_id, True))
    rejected_n  = len(auto_fixes) - accepted_n

    # ── Metrics row ──
    render_metrics({
        "Paragraphs Scanned": (doc_stats.get("total_paras", "—"), "metric-info"),
        "Auto-Fix Proposals": (len(auto_fixes), "metric-fixed"),
        "Accepted":           (accepted_n, "metric-pass"),
        "Rejected":           (rejected_n, "metric-warn"),
        "Issues Found":       (len(all_issues), "metric-fail"),
    })

    # acceptance bar
    if auto_fixes:
        pct = int(accepted_n / len(auto_fixes) * 100)
        st.markdown(
            f'<div style="font-size:0.78rem;color:#64748b;margin:-0.5rem 0 0.3rem;">{pct}% of proposed fixes accepted</div>'
            f'<div class="accept-bar-wrap"><div class="accept-bar-fill" style="width:{pct}%"></div></div>',
            unsafe_allow_html=True
        )

    st.markdown("<br>", unsafe_allow_html=True)

    # ── Tabs ──
    tab_fixes, tab_issues, tab_queries, tab_fullreport = st.tabs([
        f"🔍 Review Fixes ({len(auto_fixes)})",
        f"⚠️ All Issues ({len(all_issues)})",
        f"✍️ Author Queries ({len(queries)})",
        f"📋 Full Report",
    ])

    # ─── Tab 1: Review & Confirm Fixes ───────────────────────────────────────
    with tab_fixes:
        if not auto_fixes:
            st.success("✅ No auto-fixes proposed — the manuscript is fully compliant on checked rules!")
        else:
            st.markdown(
                '<div class="section-title">Review each proposed fix below. '
                'All are <b>accepted</b> by default — uncheck to reject. '
                '<span class="count-chip">' + str(len(auto_fixes)) + " fixes</span></div>",
                unsafe_allow_html=True
            )

            from collections import defaultdict
            by_category = defaultdict(list)
            for r in auto_fixes:
                by_category[r.category or "General"].append(r)

            # Sort categories: Errors first, then Warnings
            cat_order = ["Typography", "Spelling", "Grammar", "Punctuation", "Symbols", "Word Usage", "General"]
            sorted_cats = sorted(by_category.keys(), key=lambda c: cat_order.index(c) if c in cat_order else 99)

            for cat in sorted_cats:
                chk_states = render_category_block(cat, by_category[cat], chk_states)

            st.session_state["checkbox_states"] = chk_states

    # ─── Tab 2: All Issues ────────────────────────────────────────────────────
    with tab_issues:
        if not all_issues:
            st.success("✅ No structural or metadata issues found!")
        else:
            # Group by type
            type_groups = {
                "metadata":    ("🏷️ Metadata Issues",   [i for i in all_issues if i["type"] == "metadata"]),
                "style_fail":  ("❌ Style Rule Failures", [i for i in all_issues if i["type"] == "style_fail"]),
                "scientific":  ("🔬 Figure & Table Issues", [i for i in all_issues if i["type"] == "scientific"]),
                "reference":   ("📚 Reference Issues",   [i for i in all_issues if i["type"] == "reference"]),
                "consistency": ("🌐 Consistency Issues", [i for i in all_issues if i["type"] == "consistency"]),
            }

            for group_key, (group_label, group_items) in type_groups.items():
                if not group_items:
                    continue
                st.markdown(
                    f'<div class="cat-header"><span class="cat-header-left">{group_label}</span>'
                    f'<span class="cat-header-right">{len(group_items)} issue{"s" if len(group_items)!=1 else ""}</span></div>',
                    unsafe_allow_html=True
                )
                for item in group_items:
                    render_issue_card(item["icon"], item["title"], item["detail"], item["level"])

    # ─── Tab 3: Author Queries ────────────────────────────────────────────────
    with tab_queries:
        if not queries:
            st.success("✅ No author queries needed.")
        else:
            st.caption(f"{len(queries)} query/queries to send to the author.")
            for i, (q_type, q_text) in enumerate(queries, 1):
                st.markdown(
                    f'<div class="query-box">'
                    f'<span class="query-num">Q{i} · {html_lib.escape(q_type)}</span>'
                    f'<span class="query-text">{html_lib.escape(q_text)}</span>'
                    f'</div>',
                    unsafe_allow_html=True
                )

    # ─── Tab 4: Full Report ───────────────────────────────────────────────────
    with tab_fullreport:
        st.markdown('<div class="section-title">Complete Fix & Issue Log</div>', unsafe_allow_html=True)

        report_rows = []
        for r in all_results:
            if r.status != "Pass":
                report_rows.append({
                    "status": r.status,
                    "rule":   r.rule_id,
                    "cat":    r.category or "General",
                    "sev":    r.severity or "Warning",
                    "original":  r.original[:80] + ("…" if len(r.original) > 80 else ""),
                    "corrected": r.corrected[:80] + ("…" if len(r.corrected) > 80 else "") if r.corrected else "—",
                    "why":    rule_description(r.rule_id, r.message)[:120],
                })

        if report_rows:
            render_report_table(report_rows, [
                {"label": "Status",   "key": "status",    "cls": ""},
                {"label": "Rule",     "key": "rule",      "cls": "col-rule"},
                {"label": "Category", "key": "cat",       "cls": ""},
                {"label": "Severity", "key": "sev",       "cls": ""},
                {"label": "Original", "key": "original",  "cls": "col-original"},
                {"label": "Corrected","key": "corrected", "cls": "col-corrected"},
                {"label": "Reason",   "key": "why",       "cls": "col-msg"},
            ])
        else:
            st.success("✅ No rule violations found.")

        if all_issues:
            st.markdown('<div class="section-title" style="margin-top:1.5rem;">Structural & Metadata Issues</div>', unsafe_allow_html=True)
            issue_rows = [
                {"level": i["level"].title(), "rule": i["rule"], "title": i["title"], "detail": i["detail"][:120]}
                for i in all_issues
            ]
            render_report_table(issue_rows, [
                {"label": "Level",   "key": "level",  "cls": ""},
                {"label": "Rule",    "key": "rule",   "cls": "col-rule"},
                {"label": "Issue",   "key": "title",  "cls": ""},
                {"label": "Details", "key": "detail", "cls": "col-msg"},
            ])

    st.divider()

    # ── Apply button ──
    col_info, col_btn = st.columns([4, 1])
    col_info.markdown(
        f"**{accepted_n}** fix(es) will be applied &nbsp;·&nbsp; **{rejected_n}** rejected &nbsp;·&nbsp; **{len(all_issues)}** structural issue(s) flagged"
    )
    if col_btn.button("✅ Apply & Download", type="primary", use_container_width=True):
        for r in all_results:
            if r.status == "Auto-fixed":
                r.accepted = chk_states.get(r.fix_id, True)
        st.session_state["confirmed_results"] = all_results
        st.session_state["stage"] = "done"
        st.rerun()


# ─────────────────────────────────────────────────────────────────────────────
# STAGE 3 — APPLY & DOWNLOAD
# ─────────────────────────────────────────────────────────────────────────────
elif st.session_state.get("stage") == "done":
    render_stage_banner("done")

    confirmed_results = st.session_state["confirmed_results"]
    dom               = st.session_state["dom"]
    parser            = st.session_state["parser"]
    lang_engine       = st.session_state["lang_engine"]
    rule_engine       = st.session_state["rule_engine"]
    tmp_path          = st.session_state["tmp_path"]
    queries           = st.session_state["queries"]
    all_issues        = st.session_state["all_issues"]
    doc_stats         = st.session_state.get("doc_stats", {})

    with st.spinner("Applying confirmed fixes and generating corrected manuscript..."):
        try:
            lang_engine.apply_confirmed_language_fixes(dom, confirmed_results)
            rule_engine.apply_confirmed_fixes(dom, confirmed_results)

            out_path = tmp_path.replace(".docx", "_corrected.docx")
            parser.save_corrected_document(dom, out_path)
            
            # Read the corrected file into memory to avoid FileNotFoundError on reruns
            with open(out_path, "rb") as f:
                st.session_state["corrected_docx_bytes"] = f.read()

            accepted = [r for r in confirmed_results if r.status == "Auto-fixed" and r.accepted]
            rejected = [r for r in confirmed_results if r.status == "Auto-fixed" and not r.accepted]
            failed   = [r for r in confirmed_results if r.status == "Fail"]

        except Exception as e:
            st.error(f"❌ Error while applying fixes: {e}")
            import traceback
            st.code(traceback.format_exc(), language="python")
            st.stop()

    # Metrics
    render_metrics({
        "Fixes Applied":    (len(accepted), "metric-pass"),
        "Fixes Rejected":   (len(rejected), "metric-warn"),
        "Rules Failed":     (len(failed),   "metric-fail"),
        "Issues Flagged":   (len(all_issues),"metric-info"),
        "Author Queries":   (len(queries),  "metric-info"),
    })

    st.success(f"✅ Corrected manuscript ready! **{len(accepted)}** fix(es) applied.")

    # Download buttons
    st.markdown('<div class="section-title">📥 Download Centre</div>', unsafe_allow_html=True)
    dl1, dl2 = st.columns(2)
    with dl1:
        # Use the uploaded file directly from Streamlit memory
        if uploaded_file is not None:
            st.download_button("⬇️ Original Manuscript", data=uploaded_file.getvalue(),
                file_name="Original_Manuscript.docx",
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                use_container_width=True)
    with dl2:
        if "corrected_docx_bytes" in st.session_state:
            st.download_button("⬇️ Corrected Manuscript", data=st.session_state["corrected_docx_bytes"],
                file_name="Corrected_Manuscript.docx",
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                type="primary", use_container_width=True)

    # Result tabs
    tab_applied, tab_rejected, tab_issues, tab_queries, tab_word = st.tabs([
        f"✅ Applied ({len(accepted)})",
        f"❌ Rejected ({len(rejected)})",
        f"⚠️ All Issues ({len(all_issues)})",
        f"✍️ Author Queries ({len(queries)})",
        "📄 Word Comparison",
    ])

    with tab_applied:
        if accepted:
            render_report_table(
                [{"rule": r.rule_id, "cat": r.category, "original": r.original[:80], "corrected": r.corrected[:80], "why": rule_description(r.rule_id, r.message)[:100]} for r in accepted],
                [{"label": "Rule", "key": "rule", "cls": "col-rule"},
                 {"label": "Category", "key": "cat", "cls": ""},
                 {"label": "Original",  "key": "original",  "cls": "col-original"},
                 {"label": "→ Corrected","key": "corrected","cls": "col-corrected"},
                 {"label": "Reason",    "key": "why",       "cls": "col-msg"}]
            )
        else:
            st.info("No fixes were applied.")

    with tab_rejected:
        if rejected:
            render_report_table(
                [{"rule": r.rule_id, "cat": r.category, "original": r.original[:80], "proposed": r.corrected[:80]} for r in rejected],
                [{"label": "Rule", "key": "rule", "cls": "col-rule"},
                 {"label": "Category", "key": "cat", "cls": ""},
                 {"label": "Original",  "key": "original", "cls": "col-original"},
                 {"label": "Proposed (Rejected)", "key": "proposed", "cls": "col-msg"}]
            )
        else:
            st.info("No fixes were rejected.")

    with tab_issues:
        if all_issues:
            for item in all_issues:
                render_issue_card(item["icon"], item["title"], item["detail"], item["level"])
        else:
            st.success("✅ No structural issues found.")

    with tab_queries:
        if queries:
            for i, (q_type, q_text) in enumerate(queries, 1):
                render_query_box(i, f"[{q_type}] {q_text}")
        else:
            st.success("✅ No author queries needed.")

    with tab_word:
        st.markdown("### Using Microsoft Word's Native Comparison UI")
        st.info("For a pixel-perfect, editable side-by-side diff with Track Changes highlighting:")
        st.markdown("""
        1. Download both manuscripts using the buttons above.
        2. Open **Microsoft Word → Review tab → Compare → Compare Documents**.
        3. Set the Original and Corrected files, click **OK**.
        4. Word generates a full Track Changes view with every edit highlighted.
        """)

    try:
        os.unlink(tmp_path)
        os.unlink(out_path)
    except Exception:
        pass

# ─────────────────────────────────────────────────────────────────────────────
# No file uploaded yet
# ─────────────────────────────────────────────────────────────────────────────
else:
    if "stage" not in st.session_state:
        st.markdown("""
        <div style="text-align:center;padding:5rem 2rem;color:#64748b;">
            <div style="font-size:5rem;margin-bottom:1rem;filter:drop-shadow(0 0 30px rgba(99,179,237,0.3))">📄</div>
            <h3 style="color:#94a3b8;font-weight:700;margin:0 0 0.5rem;">Upload a manuscript to get started</h3>
            <p style="font-size:0.9rem;margin:0;">Use the sidebar to upload your <code style="background:#1e293b;padding:2px 6px;border-radius:4px;color:#93c5fd;">.docx</code> file and configure the engine.</p>
        </div>
        """, unsafe_allow_html=True)
