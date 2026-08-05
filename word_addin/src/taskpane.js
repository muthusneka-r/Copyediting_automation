// ═══════════════════════════════════════════════════════
//  Journal Engine Task Pane – taskpane.js  v6
// ═══════════════════════════════════════════════════════

let currentIssues  = [];
let currentLanguage = 'uk';   // 'uk' | 'us'
let activeCardIndex = -1;     // Which card is currently highlighted
let API_BASE = 'http://127.0.0.1:8000';  // overridden by config.json on init

// ── Load config.json then initialise Office ───────────────
fetch('../config.json')
    .then(function(r) { return r.json(); })
    .then(function(cfg) { if (cfg && cfg.api_base) API_BASE = cfg.api_base; })
    .catch(function() { /* fall back to default API_BASE */ })
    .finally(function() { /* Office.onReady is independent, no action needed */ });

// ── Init ─────────────────────────────────────────────────
Office.onReady(function(info) {
    if (info.host !== Office.HostType.Word) return;

    // Wire up main buttons
    var btnAnalyze   = document.getElementById('btn-analyze');
    var btnAcceptAll = document.getElementById('btn-accept-all');
    var btnClear     = document.getElementById('btn-clear');

    if (btnAnalyze)   btnAnalyze.addEventListener('click', analyzeDocument);
    if (btnAcceptAll) btnAcceptAll.addEventListener('click', acceptAll);
    if (btnClear)     btnClear.addEventListener('click', clearAll);

    // Start listening for Word selection changes (Navigation pane → Card)
    setupSelectionChangeListener();

    // Wire up language toggle
    var btnUK = document.getElementById('btn-lang-uk');
    var btnUS = document.getElementById('btn-lang-us');
    if (btnUK) btnUK.addEventListener('click', function() { setLanguage('uk'); });
    if (btnUS) btnUS.addEventListener('click', function() { setLanguage('us'); });

    // Wire up all filter checkboxes via IDs
    var filterIds = [
        'filter-spelling', 'filter-grammar', 'filter-punctuation',
        'filter-numbers', 'filter-symbols', 'filter-structure',
        'filter-references', 'filter-wording'
    ];
    filterIds.forEach(function(id) {
        var el = document.getElementById(id);
        if (el) {
            el.addEventListener('change', function() {
                // Sync chip visual state
                var chipId = 'chip-' + id.replace('filter-', '');
                var chip   = document.getElementById(chipId);
                if (chip) chip.classList.toggle('active', el.checked);
                // Re-render filtered list
                renderIssues();
            });
        }
    });

    // Initialise chip visual states
    filterIds.forEach(function(id) {
        var el     = document.getElementById(id);
        var chipId = 'chip-' + id.replace('filter-', '');
        var chip   = document.getElementById(chipId);
        if (el && chip && el.checked) chip.classList.add('active');
    });
});

// ── Loading Overlay ───────────────────────────────────────
function showLoader(msg) {
    var overlay = document.getElementById('loading-overlay');
    var txt     = document.getElementById('loader-text');
    if (txt) txt.textContent = msg || 'Analyzing document…';
    if (overlay) overlay.style.display = 'flex';
    var btn = document.getElementById('btn-analyze');
    if (btn) btn.disabled = true;
}

function hideLoader() {
    var overlay = document.getElementById('loading-overlay');
    if (overlay) overlay.style.display = 'none';
    var btn = document.getElementById('btn-analyze');
    if (btn) btn.disabled = false;
}

// ── Language ─────────────────────────────────────────────
function setLanguage(lang) {
    currentLanguage = lang;
    var btnUK = document.getElementById('btn-lang-uk');
    var btnUS = document.getElementById('btn-lang-us');
    if (btnUK) btnUK.classList.toggle('active', lang === 'uk');
    if (btnUS) btnUS.classList.toggle('active', lang === 'us');
    if (currentIssues.length > 0) analyzeDocument();
}

// ── Clear ────────────────────────────────────────────────
function clearAll() {
    currentIssues = [];
    activeCardIndex = -1;
    var container = document.getElementById('issues-container');
    if (container) container.innerHTML =
        '<div class="empty-state" id="initial-empty-state">' +
            '<div class="empty-state-icon">📋</div>' +
            '<p>Open a document in Word, configure the checks above, then click <strong>Analyze</strong> to begin copyediting.</p>' +
        '</div>';
    var summaryBar = document.getElementById('summary-bar');
    if (summaryBar) summaryBar.style.display = 'none';
    var btnAcceptAll = document.getElementById('btn-accept-all');
    if (btnAcceptAll) btnAcceptAll.disabled = true;
    setStatus('Configure checks above, then click Analyze.');
}

// ── Analyze ──────────────────────────────────────────────
async function analyzeDocument() {
    showLoader('Reading selected text…');
    setStatus('Reading selected text…');

    try {
        await Word.run(async function(context) {
            // 1. Try reading the active selection first
            var selection = context.document.getSelection();
            var paragraphs = selection.paragraphs;
            paragraphs.load('items');
            var body = context.document.body;
            var bodyParagraphs = body.paragraphs;
            bodyParagraphs.load('items');
            await context.sync();

            var text = '';
            var targetParagraphs = paragraphs;
            var globalIndices = [];

            if (paragraphs.items.length > 0) {
                for (var i = 0; i < paragraphs.items.length; i++) {
                    paragraphs.items[i].load('text');
                }
                for (var i = 0; i < bodyParagraphs.items.length; i++) {
                    bodyParagraphs.items[i].load('text');
                }
                await context.sync();

                // Map each selected paragraph to its global index in the document
                var lastFoundGlobalIdx = 0;
                var paraTexts = [];
                for (var i = 0; i < paragraphs.items.length; i++) {
                    var pText = (paragraphs.items[i].text || '').replace(/\r/g, '').replace(/\n/g, '');
                    if (pText.trim().length > 0) {
                        paraTexts.push(pText);
                    }
                    
                    var foundIdx = -1;
                    // Match paragraph text sequentially to find correct index (handles duplicate text correctly)
                    for (var j = lastFoundGlobalIdx; j < bodyParagraphs.items.length; j++) {
                        if (bodyParagraphs.items[j].text === paragraphs.items[i].text) {
                            foundIdx = j;
                            lastFoundGlobalIdx = j + 1;
                            break;
                        }
                    }
                    if (foundIdx === -1) {
                        for (var j = 0; j < bodyParagraphs.items.length; j++) {
                            if (bodyParagraphs.items[j].text === paragraphs.items[i].text) {
                                foundIdx = j;
                                break;
                            }
                        }
                    }
                    globalIndices.push(foundIdx !== -1 ? foundIdx : i);
                }
                text = paraTexts.join('\n');
            }

            // 2. Fall back to entire document if selection is empty/short (e.g. just a cursor blinking)
            if (!text || text.trim().length < 5) {
                showLoader('Reading full document…');
                setStatus('Reading full document…');
                
                paragraphs = bodyParagraphs;
                
                paraTexts = [];
                globalIndices = [];
                for (var i = 0; i < paragraphs.items.length; i++) {
                    var pText = (paragraphs.items[i].text || '').replace(/\r/g, '').replace(/\n/g, '');
                    paraTexts.push(pText);
                    globalIndices.push(i);
                }
                text = paraTexts.join('\n');
                targetParagraphs = paragraphs;
            }

            if (!text || text.trim().length === 0) {
                hideLoader();
                setStatus('Document is empty.');
                return;
            }

            // 3. Enforce word count limit to prevent Vercel 10s timeout
            var wordCount = text.split(/\s+/).filter(Boolean).length;
            if (wordCount > 1500) {
                hideLoader();
                setStatus('Error: Text to analyze is too large (' + wordCount + ' words). Please highlight a smaller section (under 1,500 words) to analyze.');
                return;
            }

            showLoader('Analyzing with SI Style Guide rules…');
            setStatus('Analyzing with SI Style Guide rules…');

            var response = await fetch(API_BASE + '/analyze', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    text: text,
                    target_language: currentLanguage,
                    config: 'sage_india.json'
                })
            });

            if (!response.ok) {
                throw new Error('Server error: ' + response.statusText);
            }

            var issues = await response.json();
            
            // Map each issue's local selection paragraph index to its global document index
            issues.forEach(function(issue) {
                if (issue.para_index !== undefined && globalIndices[issue.para_index] !== undefined) {
                    issue.global_para_index = globalIndices[issue.para_index];
                } else {
                    issue.global_para_index = issue.para_index;
                }
            });

            currentIssues = issues;

            hideLoader();
            renderIssues();
            updateSummaryBar(issues);

            var btnAcceptAll = document.getElementById('btn-accept-all');
            if (issues.length > 0) {
                if (btnAcceptAll) btnAcceptAll.disabled = false;
                await highlightIssues(context, issues, targetParagraphs);
            } else {
                setStatus('✅ No issues found — document is clean!');
            }
        });
    } catch (error) {
        hideLoader();
        console.error(error);
        setStatus('Error: ' + error.message);
    }
}

// ── Summary Bar ──────────────────────────────────────────
function updateSummaryBar(issues) {
    var bar = document.getElementById('summary-bar');
    if (!bar) return;

    var actionable = issues.filter(function(i) { return i.original; });
    var errors     = actionable.filter(function(i) { return (i.severity || '').toLowerCase() === 'error'; }).length;
    var warnings   = actionable.filter(function(i) { return (i.severity || '').toLowerCase() === 'warning'; }).length;

    var elTotal    = document.getElementById('sum-total');
    var elErrors   = document.getElementById('sum-errors');
    var elWarnings = document.getElementById('sum-warnings');
    if (elTotal)    elTotal.textContent    = actionable.length + ' issues';
    if (elErrors)   elErrors.textContent   = errors    + ' errors';
    if (elWarnings) elWarnings.textContent = warnings  + ' warnings';

    bar.style.display = actionable.length > 0 ? 'flex' : 'none';
}

// ── Highlight ────────────────────────────────────────────
async function highlightIssues(context, issues, targetParagraphs) {
    targetParagraphs.load('items');
    await context.sync();

    for (var i = 0; i < issues.length; i++) {
        var issue = issues[i];
        if (!issue.original || issue.original.trim() === '') continue;

        var idx = issue.para_index;
        if (idx === undefined || idx < 0 || idx >= targetParagraphs.items.length) continue;

        try {
            var para = targetParagraphs.items[idx];
            if (issue.original.length > 250) {
                para.font.highlightColor = 'Yellow';
            } else {
                var sr = para.search(issue.original, { matchCase: true });
                sr.load('items');
                await context.sync();
                for (var j = 0; j < sr.items.length; j++) {
                    sr.items[j].font.highlightColor = 'Yellow';
                }
            }
        } catch(e) { /* skip unhighlightable paragraphs */ }
    }
    await context.sync();
}

// ── Render Issues ────────────────────────────────────────
function renderIssues() {
    var container = document.getElementById('issues-container');
    if (!container) return;
    container.innerHTML = '';

    // Null-safe filter reads
    function isChecked(id) {
        var el = document.getElementById(id);
        return el ? el.checked : true;
    }

    var fSpelling    = isChecked('filter-spelling');
    var fGrammar     = isChecked('filter-grammar');
    var fPunctuation = isChecked('filter-punctuation');
    var fNumbers     = isChecked('filter-numbers');
    var fSymbols     = isChecked('filter-symbols');
    var fStructure   = isChecked('filter-structure');
    var fReferences  = isChecked('filter-references');
    var fWording     = isChecked('filter-wording');

    var visibleCount  = 0;
    var manualCount   = 0;

    currentIssues.forEach(function(issue, index) {
        if (!issue.original) return;

        var cat = (issue.category || '').toLowerCase();

        // Categorise
        var isSpelling    = cat.includes('spelling');
        var isGrammar     = cat.includes('grammar');
        var isPunct       = cat.includes('punctuation') || cat.includes('typography');
        var isNumbers     = cat.includes('numbers') || cat.includes('units');
        var isSymbols     = cat.includes('symbols');
        var isStructure   = cat.includes('format') || cat.includes('struct') || cat.includes('dates');
        var isReferences  = cat.includes('references');
        var isWording     = cat.includes('word') || cat.includes('ai');
        var isOther       = !isSpelling && !isGrammar && !isPunct && !isNumbers && !isSymbols && !isStructure && !isReferences && !isWording;

        var show = false;
        if (isSpelling   && fSpelling)    show = true;
        if (isGrammar    && fGrammar)     show = true;
        if (isPunct      && fPunctuation) show = true;
        if (isNumbers    && fNumbers)     show = true;
        if (isSymbols    && fSymbols)     show = true;
        if (isStructure  && fStructure)   show = true;
        if (isReferences && fReferences)  show = true;
        if (isWording    && fWording)     show = true;
        if (isOther      && fWording)     show = true;  // default uncategorised to Wording

        if (!show) return;
        visibleCount++;
        if (!issue.corrected) manualCount++;

        var sev      = (issue.severity || 'warning').toLowerCase();
        var sevClass  = sev === 'error' ? 'badge-error' : 'badge-warning';
        var cardClass = sev === 'error' ? 'severity-error' : 'severity-warning';

        var correctedHtml = issue.corrected
            ? '<span class="preview-arrow">→</span><span class="preview-corrected">' + escHtml(issue.corrected) + '</span>'
            : '<span style="color:#9aa5b4;font-size:0.75rem;">(manual review)</span>';

        var card = document.createElement('div');
        card.className = 'issue-card ' + cardClass;
        card.id        = 'issue-' + index;
        card.title     = 'Click to navigate in document';

        card.innerHTML =
            '<div class="issue-header">' +
                '<span class="issue-rule">' + escHtml(issue.rule_id) + '</span>' +
                '<div class="issue-badges">' +
                    '<span class="badge badge-category">' + escHtml(issue.category) + '</span>' +
                    '<span class="badge ' + sevClass + '">' + escHtml(issue.severity || 'Warn') + '</span>' +
                '</div>' +
            '</div>' +
            '<div class="issue-msg">' + escHtml(issue.message) + '</div>' +
            '<div class="preview-box" id="preview-' + index + '">' +
                '<span class="preview-original">' + escHtml(issue.original) + '</span>' +
                correctedHtml +
            '</div>' +
            '<div class="card-actions">' +
                (issue.corrected
                    ? '<button class="btn-action accept" data-action="accept" data-index="' + index + '">✔ Accept</button>'
                    : '') +
                '<button class="btn-action edit"   data-action="edit"   data-index="' + index + '">✎ Edit</button>' +
                '<button class="btn-action ignore" data-action="ignore" data-index="' + index + '">✕ Ignore</button>' +
            '</div>';

        // Click card body → navigate
        card.addEventListener('click', function(e) {
            var t = e.target;
            // Ignore clicks on buttons or inputs
            if (t.tagName === 'BUTTON' || t.tagName === 'INPUT') return;
            navigateToIssue(index);
        });

        // Wire action buttons
        var btns = card.querySelectorAll('[data-action]');
        btns.forEach(function(btn) {
            btn.addEventListener('click', function(e) {
                e.stopPropagation();
                var action = btn.getAttribute('data-action');
                var idx    = parseInt(btn.getAttribute('data-index'), 10);
                if (action === 'accept') applyFix(idx);
                if (action === 'edit')   editFix(idx);
                if (action === 'ignore') ignoreFix(idx);
            });
        });

        container.appendChild(card);
    });

    if (currentIssues.length > 0) {
        var statusMsg = 'Showing ' + visibleCount + ' of ' + currentIssues.length + ' issues.';
        if (manualCount > 0) statusMsg += ' (' + manualCount + ' need manual review)';
        setStatus(statusMsg);
    }

    if (visibleCount === 0 && currentIssues.length > 0) {
        container.innerHTML =
            '<div class="empty-state">' +
                '<div class="empty-state-icon">🎉</div>' +
                '<p>No issues match the selected filters.</p>' +
            '</div>';
    }
}

// ── Bidirectional Navigation ────────────────────────────

/**
 * Highlight the active card in the task pane and scroll it into view.
 */
function highlightActiveCard(index) {
    // Remove previous active state
    if (activeCardIndex >= 0) {
        var prev = document.getElementById('issue-' + activeCardIndex);
        if (prev) prev.classList.remove('card-active');
    }
    activeCardIndex = index;
    var card = document.getElementById('issue-' + index);
    if (card) {
        card.classList.add('card-active');
        card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
}

/**
 * Listen for Word paragraph selection changes.
 * When the user clicks in the document, find the matching card and highlight it.
 */
function setupSelectionChangeListener() {
    try {
        Office.context.document.addHandlerAsync(
            Office.EventType.DocumentSelectionChanged,
            function() {
                // Debounce to avoid too many calls
                clearTimeout(window._selectionTimer);
                window._selectionTimer = setTimeout(syncSelectionToCard, 300);
            }
        );
    } catch(e) {
        console.warn('Selection change listener not supported:', e);
    }
}

/**
 * Detect which paragraph is currently selected in Word and
 * highlight the corresponding card in the task pane.
 */
async function syncSelectionToCard() {
    if (currentIssues.length === 0) return;
    try {
        await Word.run(async function(context) {
            var selection  = context.document.getSelection();
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('items');
            selection.load('text');
            await context.sync();

            var selText = (selection.text || '').trim();
            if (!selText) return;

            // Match selected text to a global_para_index
            for (var i = 0; i < currentIssues.length; i++) {
                var issue = currentIssues[i];
                if (!issue.original) continue;
                var paraIdx = issue.global_para_index !== undefined ? issue.global_para_index : issue.para_index;
                if (paraIdx >= 0 && paraIdx < paragraphs.items.length) {
                    var paraText = (paragraphs.items[paraIdx].text || '').trim();
                    // If the selected text is inside or matches this paragraph
                    if (paraText && selText && paraText.includes(selText)) {
                        // Find the first card that matches this global index
                        for (var j = 0; j < currentIssues.length; j++) {
                            var jIdx = currentIssues[j].global_para_index !== undefined ? currentIssues[j].global_para_index : currentIssues[j].para_index;
                            if (jIdx === paraIdx &&
                                document.getElementById('issue-' + j)) {
                                highlightActiveCard(j);
                                return;
                            }
                        }
                    }
                }
            }
        });
    } catch(e) { /* silently ignore */ }
}

// ── Navigate ─────────────────────────────────────────────
async function navigateToIssue(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    // Highlight the card in the task pane
    highlightActiveCard(index);
    try {
        await Word.run(async function(context) {
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('items');
            await context.sync();
            var idx = issue.global_para_index !== undefined ? issue.global_para_index : issue.para_index;
            if (idx < 0 || idx >= paragraphs.items.length) return;
            var para = paragraphs.items[idx];
            if (issue.original.length > 250) {
                para.select();
            } else {
                var sr = para.search(issue.original, { matchCase: true });
                sr.load('items');
                await context.sync();
                if (sr.items.length > 0) sr.items[0].select();
            }
            await context.sync();
        });
    } catch(e) { console.error(e); }
}

// ── Apply Fix ────────────────────────────────────────────
async function applyFix(index) {
    var issue = currentIssues[index];
    if (!issue || !issue.corrected) return;
    try {
        await Word.run(async function(context) {
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('items');
            await context.sync();
            var idx = issue.para_index;
            if (idx < 0 || idx >= paragraphs.items.length) return;
            var para = paragraphs.items[idx];
            if (issue.original.length > 250) {
                para.insertText(issue.corrected, Word.InsertLocation.replace);
                para.font.highlightColor = null;
            } else {
                var sr = para.search(issue.original, { matchCase: true });
                sr.load('items');
                await context.sync();
                if (sr.items.length > 0) {
                    sr.items[0].insertText(issue.corrected, Word.InsertLocation.replace);
                    sr.items[0].font.highlightColor = null;
                }
            }
            await context.sync();
        });
        logAudit(issue, 'ACCEPTED', issue.corrected);
        removeIssueCard(index);
    } catch(e) {
        console.error(e);
        setStatus('Error applying fix: ' + e.message);
    }
}

// ── Ignore Fix ───────────────────────────────────────────
function ignoreFix(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    Word.run(async function(context) {
        var paragraphs = context.document.body.paragraphs;
        paragraphs.load('items');
        await context.sync();
        var idx = issue.para_index;
        if (idx < 0 || idx >= paragraphs.items.length) return;
        var para = paragraphs.items[idx];
        if (issue.original.length > 250) {
            para.font.highlightColor = null;
        } else {
            var sr = para.search(issue.original, { matchCase: true });
            sr.load('items');
            await context.sync();
            for (var j = 0; j < sr.items.length; j++) sr.items[j].font.highlightColor = null;
        }
        await context.sync();
    }).catch(console.error);
    logAudit(issue, 'IGNORED', '');
    removeIssueCard(index);
}

// ── Edit Fix ─────────────────────────────────────────────
function editFix(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    var preview = document.getElementById('preview-' + index);
    if (!preview) return;

    // Store original HTML so Cancel can restore it
    var originalHtml = preview.innerHTML;

    preview.innerHTML =
        '<div class="edit-row">' +
            '<span class="preview-original">' + escHtml(issue.original) + '</span>' +
            '<span class="preview-arrow">→</span>' +
            '<input class="edit-input" type="text" id="edit-input-' + index + '" value="' + escAttr(issue.corrected || '') + '" />' +
            '<button class="btn-save" id="btn-save-' + index + '">Save</button>' +
            '<button class="btn-cancel" id="btn-cancel-' + index + '">✕</button>' +
        '</div>';

    var input     = document.getElementById('edit-input-' + index);
    var saveBtn   = document.getElementById('btn-save-' + index);
    var cancelBtn = document.getElementById('btn-cancel-' + index);

    if (input) {
        input.focus();
        input.select();
        input.addEventListener('keyup', function(e) {
            if (e.key === 'Enter')  saveEdit(index);
            if (e.key === 'Escape') preview.innerHTML = originalHtml;
        });
    }
    if (saveBtn)   saveBtn.addEventListener('click',   function() { saveEdit(index); });
    if (cancelBtn) cancelBtn.addEventListener('click', function() { preview.innerHTML = originalHtml; });
}

function saveEdit(index) {
    var input = document.getElementById('edit-input-' + index);
    if (input) {
        currentIssues[index].corrected = input.value;
        applyFix(index);
    }
}

// ── Accept All (Batched) ──────────────────────────────────
async function acceptAll() {
    // Collect only fixable issues (those with a corrected value)
    var fixable = [];
    for (var i = 0; i < currentIssues.length; i++) {
        if (currentIssues[i].corrected && document.getElementById('issue-' + i)) {
            fixable.push({ index: i, issue: currentIssues[i] });
        }
    }

    var manualOnly = currentIssues.filter(function(iss) { return !iss.corrected; }).length;

    if (fixable.length === 0) {
        setStatus('No auto-fixable issues remaining.');
        return;
    }

    setStatus('Applying ' + fixable.length + ' fix(es)…');
    showLoader('Applying ' + fixable.length + ' fix(es)…');

    try {
        // ── Single Word.run batch — one round trip for all fixes ──────────
        await Word.run(async function(context) {
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('items');
            await context.sync();

            // Group fixes by paragraph index (apply multiple fixes per para)
            var byPara = {};
            fixable.forEach(function(f) {
                var pidx = f.issue.para_index;
                if (!byPara[pidx]) byPara[pidx] = [];
                byPara[pidx].push(f);
            });

            var total    = fixable.length;
            var applied  = 0;

            for (var pidx in byPara) {
                pidx = parseInt(pidx, 10);
                if (pidx < 0 || pidx >= paragraphs.items.length) continue;
                var para  = paragraphs.items[pidx];
                var fixes = byPara[pidx];

                for (var k = 0; k < fixes.length; k++) {
                    var issue = fixes[k].issue;
                    applied++;
                    showLoader('Applying fix ' + applied + ' of ' + total + '…');

                    if (issue.original.length > 250) {
                        para.insertText(issue.corrected, Word.InsertLocation.replace);
                        para.font.highlightColor = null;
                    } else {
                        var sr = para.search(issue.original, { matchCase: true });
                        sr.load('items');
                        await context.sync();
                        if (sr.items.length > 0) {
                            sr.items[0].insertText(issue.corrected, Word.InsertLocation.replace);
                            sr.items[0].font.highlightColor = null;
                        }
                    }
                }
            }

            await context.sync();
        });

        // Log audit + remove cards for all fixed issues
        fixable.forEach(function(f) {
            logAudit(f.issue, 'ACCEPTED', f.issue.corrected);
            removeIssueCard(f.index);
        });

        hideLoader();

        var summaryParts = ['✅ ' + fixable.length + ' fix(es) applied.'];
        if (manualOnly > 0) summaryParts.push(manualOnly + ' issue(s) require manual review.');
        setStatus(summaryParts.join(' '));

        var btnAcceptAll = document.getElementById('btn-accept-all');
        if (btnAcceptAll) btnAcceptAll.disabled = true;

    } catch(e) {
        hideLoader();
        console.error(e);
        setStatus('Error during batch accept: ' + e.message);
    }
}

// ── Helpers ──────────────────────────────────────────────
function removeIssueCard(index) {
    var card = document.getElementById('issue-' + index);
    if (card) {
        card.style.transition = 'opacity 0.2s ease, transform 0.2s ease';
        card.style.opacity    = '0';
        card.style.transform  = 'translateX(12px)';
        setTimeout(function() { if (card.parentNode) card.parentNode.removeChild(card); }, 220);
    }
}

function setStatus(msg) {
    var el = document.getElementById('status-message');
    if (el) el.innerText = msg;
}

function escHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
}

function escAttr(str) {
    if (str === null || str === undefined) return '';
    return String(str).replace(/"/g, '&quot;');
}

function logAudit(issue, action, appliedText) {
    fetch(API_BASE + '/audit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            rule_id:   issue.rule_id,
            action:    action,
            original:  issue.original,
            suggested: issue.corrected,
            applied:   appliedText
        })
    }).catch(console.error);
}
