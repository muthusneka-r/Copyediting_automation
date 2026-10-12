// ═══════════════════════════════════════════════════════
//  Journal Engine Task Pane – taskpane.js  v7
// ═══════════════════════════════════════════════════════

let currentIssues  = [];
let currentLanguage = 'uk';   // 'uk' | 'us'
let currentProfile  = 'sage_india'; // 'sage_india' | 'unisc_risepoint'
let geminiApiKey    = '';     // Custom client Gemini API key
let activeCardIndex = -1;     // Which card is currently highlighted
let API_BASE = 'http://127.0.0.1:8000';  // overridden by config.json on init
let dismissedDocRules = new Set();
let dismissedIssueIds = new Set();

function getIssueUid(issue) {
    if (!issue) return '';
    return (issue.rule_id || '') + '::' + (issue.para_index !== undefined ? issue.para_index : -1) + '::' + (issue.original || '') + '::' + (issue.message || '');
}

function normalizeText(txt) {
    return (txt || '').replace(/[\r\n\s]+/g, ' ').trim();
}

function escapeRegExp(string) {
    return string.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Given the raw OOXML string of a single paragraph, returns the effective
 * (post-Track-Changes) text by:
 *   - Keeping text inside <w:r> (normal runs) and <w:ins> (insertions)
 *   - Dropping all text inside <w:del> (deleted runs)
 * Falls back to the raw 'fallback' string if parsing fails.
 */
function _effectiveParaText(ooxml, fallback) {
    try {
        var parser = new DOMParser();
        var xmlDoc = parser.parseFromString(ooxml, 'application/xml');
        var parseErr = xmlDoc.querySelector('parsererror');
        if (parseErr) return fallback || '';

        // Remove all w:del subtrees before collecting text
        var W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main';
        var delNodes = xmlDoc.getElementsByTagNameNS(W, 'del');
        // Convert to array first — live NodeList shrinks as we remove
        var delArr = Array.prototype.slice.call(delNodes);
        for (var d = 0; d < delArr.length; d++) {
            if (delArr[d].parentNode) delArr[d].parentNode.removeChild(delArr[d]);
        }

        // Collect text from <w:t> nodes and <m:t> nodes
        // Preserve order by walking the DOM instead of getElementsByTagNameNS
        var parts = [];
        var mathNS = 'http://schemas.openxmlformats.org/officeDocument/2006/math';
        
        function traverse(node) {
            if (node.nodeType === 1) { // Element
                if (node.namespaceURI === W && node.localName === 't') {
                    parts.push(node.textContent || '');
                } else if (node.namespaceURI === mathNS && node.localName === 'oMath') {
                    // Extract all <m:t> text inside the math equation
                    var mNodes = node.getElementsByTagNameNS(mathNS, 't');
                    var mText = [];
                    for (var i = 0; i < mNodes.length; i++) {
                        mText.push(mNodes[i].textContent || '');
                    }
                    // Insert boundary spaces around math, identical to the backend
                    parts.push(mText.join('') + ' ');
                    return; // Don't traverse inside oMath since we handled it
                } else {
                    for (var c = 0; c < node.childNodes.length; c++) {
                        traverse(node.childNodes[c]);
                    }
                }
            }
        }
        traverse(xmlDoc.documentElement);
        
        return parts.join('');
    } catch (e) {
        return fallback || '';
    }
}

// ── Load config.json then initialise Office ───────────────
var isLocalHost = (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1');
if (!isLocalHost) {
    API_BASE = window.location.origin;
}
fetch('../config.json')
    .then(function(r) { return r.json(); })
    .then(function(cfg) {
        if (cfg && cfg.api_base) {
            // Only use config.json api_base if on local dev or if cfg.api_base is an external hosted URL
            if (isLocalHost || !cfg.api_base.includes('localhost')) {
                API_BASE = cfg.api_base;
            }
        }
    })
    .catch(function() { /* fall back to default API_BASE */ })
    .finally(function() { /* Office.onReady is independent, no action needed */ });

// ── Init ─────────────────────────────────────────────────
Office.onReady(function(info) {
    if (info.host !== Office.HostType.Word) return;



    // Wire up profile selector programmatically
    var selectProfile = document.getElementById('profile-select');
    if (selectProfile) {
        selectProfile.addEventListener('change', function() {
            setProfile(this.value);
        });
    }

    // Wire up main buttons
    var btnAnalyze   = document.getElementById('btn-analyze');
    var btnAcceptAll = document.getElementById('btn-accept-all');
    var btnClear     = document.getElementById('btn-clear');

    if (btnAnalyze)   btnAnalyze.addEventListener('click', analyzeDocument);
    if (btnAcceptAll) btnAcceptAll.addEventListener('click', acceptAll);
    if (btnClear)     btnClear.addEventListener('click', clearAll);

    // Start listening for Word selection changes (Navigation pane → Card)
    setupSelectionChangeListener();

    // Language is automatically determined by style profile

    // Load persisted profile, language and API key
    try {
        var savedProfile = localStorage.getItem('selected_profile');
        if (savedProfile) {
            setProfile(savedProfile);
        } else {
            setProfile('sage_india.json');
        }
        var savedApiKey = localStorage.getItem('gemini_api_key');
        var keyInput = document.getElementById('api-key-input');
        if (savedApiKey) {
            geminiApiKey = savedApiKey;
            if (keyInput) keyInput.value = savedApiKey;
        }
        if (keyInput) {
            keyInput.addEventListener('change', function() {
                saveApiKey(this.value);
                clearAll();
            });
        }
    } catch(e) {}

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
    var display = document.getElementById('lang-display');
    if (display) {
        var labelMap = {
            'en-GB-oxford': '🇬🇧 British (Oxford -ize)',
            'en-GB':        '🇬🇧 British (SI)',
            'en-AU':        '🇦🇺 Australian (Macquarie)'
        };
        display.textContent = labelMap[lang] || lang;
    }
    try {
        localStorage.setItem('selected_language', lang);
    } catch(e) {}
}

function setProfile(profile) {
    currentProfile = profile;
    
    var langMap = {
        'sage_india.json':      'en-GB',
        'jsd.json':             'en-GB-oxford',
        'unisc_risepoint.json': 'en-AU'
    };
    var targetLang = langMap[profile] || 'en-GB';
    setLanguage(targetLang);
    
    var subtitle = document.getElementById('header-profile-subtitle');
    if (subtitle) {
        var subtitleMap = {
            'sage_india.json':      'SI Style Guide Copyeditor',
            'jsd.json':             'JSD Journal Copyeditor (SI Extended)',
            'unisc_risepoint.json': 'UniSC / Risepoint Copyeditor'
        };
        subtitle.textContent = subtitleMap[profile] || 'SI Style Guide Copyeditor';
    }
    var select = document.getElementById('profile-select');
    if (select && select.value !== profile) {
        select.value = profile;
    }
    try {
        localStorage.setItem('selected_profile', profile);
    } catch(e) {}
    clearAll(); // Invalidate stale results and highlights
}

function saveApiKey(val) {
    geminiApiKey = val;
    try {
        localStorage.setItem('gemini_api_key', val);
    } catch(e) {}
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

    // Clear highlights from the document
    Word.run(async function(context) {
        var paragraphs = context.document.body.paragraphs;
        paragraphs.load('items');
        await context.sync();
        for (var i = 0; i < paragraphs.items.length; i++) {
            paragraphs.items[i].font.highlightColor = null;
        }
        await context.sync();
    }).catch(console.error);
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
                // Load .text and request OOXML (for clean TC text)
                var ooxmlResults = [];
                for (var i = 0; i < paragraphs.items.length; i++) {
                    paragraphs.items[i].load('text');
                    ooxmlResults.push(paragraphs.items[i].getOoxml());
                }
                for (var i = 0; i < bodyParagraphs.items.length; i++) {
                    bodyParagraphs.items[i].load('text');
                }
                await context.sync();

                // Map each selected paragraph to its global index in the document
                var lastFoundGlobalIdx = 0;
                var paraTexts = [];
                for (var i = 0; i < paragraphs.items.length; i++) {
                    // Use raw .text for index matching (navigation)
                    var rawText = (paragraphs.items[i].text || '').replace(/\r/g, '').replace(/\n/g, '');
                    // Use OOXML-cleaned text for analysis (excludes deleted runs)
                    var cleanText = _effectiveParaText(ooxmlResults[i].value, rawText);
                    cleanText = cleanText.replace(/\r/g, '').replace(/\n/g, '');

                    if (cleanText.trim().length > 0) {
                        paraTexts.push(cleanText);

                        var foundIdx = -1;
                        // Match using raw text so we locate the actual paragraph position
                        for (var j = lastFoundGlobalIdx; j < bodyParagraphs.items.length; j++) {
                            if (normalizeText(bodyParagraphs.items[j].text) === normalizeText(rawText)) {
                                foundIdx = j;
                                lastFoundGlobalIdx = j + 1;
                                break;
                            }
                        }
                        if (foundIdx === -1) {
                            for (var j = 0; j < bodyParagraphs.items.length; j++) {
                                if (normalizeText(bodyParagraphs.items[j].text) === normalizeText(rawText)) {
                                    foundIdx = j;
                                    break;
                                }
                            }
                        }
                        globalIndices.push(foundIdx !== -1 ? foundIdx : i);
                    }
                }
                text = paraTexts.join('\n');
            }

            // 2. Fall back to entire document if selection is empty/short (e.g. just a cursor blinking)
            if (!text || text.trim().length < 5) {
                showLoader('Reading full document…');
                setStatus('Reading full document…');

                paragraphs = bodyParagraphs;

                // Request OOXML for clean TC-aware text
                var ooxmlResults = [];
                for (var i = 0; i < paragraphs.items.length; i++) {
                    ooxmlResults.push(paragraphs.items[i].getOoxml());
                }
                await context.sync();

                paraTexts = [];
                globalIndices = [];
                for (var i = 0; i < paragraphs.items.length; i++) {
                    var rawText = (paragraphs.items[i].text || '').replace(/\r/g, '').replace(/\n/g, '');
                    var cleanText = _effectiveParaText(ooxmlResults[i].value, rawText);
                    cleanText = cleanText.replace(/\r/g, '').replace(/\n/g, '');
                    if (cleanText.trim().length > 0) {
                        paraTexts.push(cleanText);
                        globalIndices.push(i);
                    }
                }
                text = paraTexts.join('\n');
                targetParagraphs = paragraphs;
            }

            if (!text || text.trim().length === 0) {
                hideLoader();
                setStatus('Document is empty.');
                return;
            }

            // 3. Enforce word count limit to prevent server timeout
            var wordCount = text.split(/\s+/).filter(Boolean).length;
            if (wordCount > 1500) {
                hideLoader();
                setStatus('ℹ️ Selection is ' + wordCount + ' words. The current text-analysis endpoint processes up to 1,500 words per request. Please highlight a section or chapter (under 1,500 words) to analyze.');
                return;
            }

            var profileLabelMap = {
                'sage_india.json':      'SI Style Guide rules…',
                'jsd.json':             'JSD Journal rules…',
                'unisc_risepoint.json': 'UniSC / Risepoint rules…'
            };
            var profileLabel = profileLabelMap[currentProfile] || 'SI Style Guide rules…';
            showLoader('Analyzing with ' + profileLabel);
            setStatus('Analyzing with ' + profileLabel);

            // currentProfile already contains the .json extension (e.g. 'jsd.json')
            var configName = currentProfile.endsWith('.json') ? currentProfile : currentProfile + '.json';
            var isSelection = (targetParagraphs !== bodyParagraphs);
            var fullDocText = '';
            if (isSelection && bodyParagraphs && bodyParagraphs.items.length > 0) {
                var bTexts = [];
                for (var bi = 0; bi < bodyParagraphs.items.length; bi++) {
                    var bt = (bodyParagraphs.items[bi].text || '').replace(/\r/g, '').replace(/\n/g, '');
                    if (bt.trim().length > 0) bTexts.push(bt);
                }
                fullDocText = bTexts.join('\n');
            }

            var response = await fetch(API_BASE + '/analyze', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    text: text,
                    target_language: currentLanguage,
                    config: configName,
                    gemini_api_key: geminiApiKey || '',
                    is_selection: isSelection,
                    full_text: isSelection ? fullDocText : text
                })
            });

            if (!response.ok) {
                throw new Error('Server error: ' + response.statusText);
            }

            var issues = await response.json();
            
            // Map and verify each issue against the current document state
            var verifiedIssues = [];
            var droppedIssuesCount = 0;

            issues.forEach(function(issue) {
                var uid = getIssueUid(issue);
                var isDocLevel = !!issue.is_document_level || (issue.para_index !== undefined && issue.para_index < 0);
                
                // Case A: Document-level finding (no specific paragraph index or negative)
                if (isDocLevel) {
                    issue.is_document_level = true;
                    issue.global_para_index = -1;
                    if (dismissedDocRules.has(issue.rule_id) || dismissedIssueIds.has(uid)) {
                        issue.dismissed = true;
                        return;
                    }
                    verifiedIssues.push(issue);
                    return;
                }

                if (dismissedIssueIds.has(uid)) {
                    issue.dismissed = true;
                    return;
                }

                // Case B: Paragraph-specific finding
                var localIdx = issue.para_index;
                if (localIdx >= 0 && localIdx < paragraphs.items.length) {
                    var rawText = paragraphs.items[localIdx].text || '';
                    var ooxmlVal = (ooxmlResults && ooxmlResults[localIdx]) ? ooxmlResults[localIdx].value : '';
                    var cleanText = _effectiveParaText(ooxmlVal, rawText);
                    
                    var exists = false;
                    if (!issue.original || issue.original.trim() === '') {
                        exists = true;
                    } else if (issue.rule_id === 'AUTHOR_QUERY' || issue.rule_id === 'LANG_GEMINI_AI') {
                        exists = rawText.trim().length > 0;
                    } else {
                        exists = rawText.includes(issue.original) || cleanText.includes(issue.original);
                    }
                    
                    if (exists) {
                        issue.global_para_index = (globalIndices && globalIndices[localIdx] !== undefined) ? globalIndices[localIdx] : localIdx;
                        verifiedIssues.push(issue);
                    } else {
                        droppedIssuesCount++;
                    }
                } else {
                    droppedIssuesCount++;
                }
            });

            currentIssues = verifiedIssues;

            hideLoader();
            renderIssues();
            updateSummaryBar(verifiedIssues);

            var btnAcceptAll = document.getElementById('btn-accept-all');
            if (verifiedIssues.length > 0) {
                if (btnAcceptAll) btnAcceptAll.disabled = false;
                await highlightIssues(context, verifiedIssues, targetParagraphs);
            } else if (issues.length > 0 && verifiedIssues.length === 0) {
                // Findings were returned by backend but could not be verified against the current text
                setStatus('⚠️ ' + issues.length + ' findings returned, but none could be matched to the selected text range.');
            } else {
                // Genuine zero issues
                var scopeNote = (paragraphs === bodyParagraphs) ? 'Entire document is clean!' : 'Selected section is clean!';
                setStatus('✅ No issues found — ' + scopeNote);
            }
        });
    } catch (error) {
        hideLoader();
        console.error(error);
        setStatus('Analysis failed: ' + error.message);
    }
}

// ── Summary Bar ──────────────────────────────────────────
function updateSummaryBar(issues) {
    var bar = document.getElementById('summary-bar');
    if (!bar) return;

    var list = issues || currentIssues;
    var actionable = list.filter(function(i) {
        return !i.dismissed && (i.original || i.is_document_level || i.rule_id === 'AUTHOR_QUERY' || (i.para_index !== undefined && i.para_index < 0));
    });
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

// ── Create Issue Card ────────────────────────────────────
function createIssueCard(issue, index, isDocLevel) {
    var card = document.createElement('div');
    card.id = 'issue-' + index;

    var isAuthorQuery = (issue.rule_id === 'AUTHOR_QUERY');
    if (isAuthorQuery) {
        card.className = 'issue-card severity-query' + (isDocLevel ? ' doc-level-card' : '');
        card.title = isDocLevel ? 'Author Query — Manuscript-wide query' : 'Author Query — for communication with the author only';
        card.innerHTML =
            '<div class="issue-header">' +
                '<span class="issue-rule" style="color:#1d6fa5;">❓ Author Query</span>' +
                '<div class="issue-badges">' +
                    '<span class="badge badge-query">' + escHtml(issue.category) + '</span>' +
                    (isDocLevel ? '<span class="badge badge-doc-level">Doc-wide</span>' : '') +
                    '<span class="badge badge-aq">AQ</span>' +
                '</div>' +
            '</div>' +
            '<div class="issue-msg aq-msg">' + escHtml(issue.message) + '</div>' +
            (isDocLevel ? '<div class="doc-level-note">📄 Document-level query (applies across the manuscript)</div>' : '') +
            '<div class="card-actions">' +
                '<button class="btn-action ignore" data-action="ignore" data-index="' + index + '">✕ Dismiss</button>' +
            '</div>';

        var dismissBtn = card.querySelector('[data-action="ignore"]');
        if (dismissBtn) {
            dismissBtn.addEventListener('click', function(e) {
                e.stopPropagation();
                ignoreFix(index);
            });
        }
        return card;
    }

    var sev = (issue.severity || 'warning').toLowerCase();
    var sevClass = sev === 'error' ? 'badge-error' : 'badge-warning';
    var cardClass = (sev === 'error' ? 'severity-error' : 'severity-warning') + (isDocLevel ? ' doc-level-card' : '');

    var correctedHtml = issue.corrected
        ? '<span class="preview-arrow">→</span><span class="preview-corrected">' + escHtml(issue.corrected) + '</span>'
        : (isDocLevel ? '' : '<span style="color:#9aa5b4;font-size:0.75rem;">(manual review)</span>');

    var previewBoxHtml = '';
    if (!isDocLevel && (issue.original || issue.corrected)) {
        previewBoxHtml =
            '<div class="preview-box" id="preview-' + index + '">' +
                (issue.original ? '<span class="preview-original">' + escHtml(issue.original) + '</span>' : '') +
                correctedHtml +
            '</div>';
    }

    var navHint = isDocLevel ? 'Document-level finding' : 'Click to navigate in document';
    card.className = 'issue-card ' + cardClass;
    card.title = navHint;

    var actionsHtml = '';
    if (isDocLevel) {
        actionsHtml = '<button class="btn-action ignore" data-action="ignore" data-index="' + index + '">✕ Dismiss</button>';
    } else {
        actionsHtml =
            (issue.corrected
                ? '<button class="btn-action accept" data-action="accept" data-index="' + index + '">✔ Accept</button>'
                : '') +
            (issue.original ? '<button class="btn-action edit" data-action="edit" data-index="' + index + '">✎ Edit</button>' : '') +
            '<button class="btn-action ignore" data-action="ignore" data-index="' + index + '">✕ Ignore</button>';
    }

    card.innerHTML =
        '<div class="issue-header">' +
            '<span class="issue-rule">' + escHtml(issue.rule_id) + '</span>' +
            '<div class="issue-badges">' +
                '<span class="badge badge-category">' + escHtml(issue.category) + '</span>' +
                (isDocLevel ? '<span class="badge badge-doc-level">Doc-wide</span>' : '') +
                '<span class="badge ' + sevClass + '">' + escHtml(issue.severity || 'Warn') + '</span>' +
            '</div>' +
        '</div>' +
        '<div class="issue-msg">' + escHtml(issue.message) + '</div>' +
        (isDocLevel ? '<div class="doc-level-note">📄 Document-level finding (not tied to a specific paragraph)</div>' : '') +
        previewBoxHtml +
        '<div class="card-actions">' + actionsHtml + '</div>';

    if (!isDocLevel) {
        card.addEventListener('click', function(e) {
            var t = e.target;
            if (t.tagName === 'BUTTON' || t.tagName === 'INPUT') return;
            navigateToIssue(index);
        });
    }

    var btns = card.querySelectorAll('[data-action]');
    btns.forEach(function(btn) {
        btn.addEventListener('click', function(e) {
            e.stopPropagation();
            var action = btn.getAttribute('data-action');
            var idx = parseInt(btn.getAttribute('data-index'), 10);
            if (action === 'accept') applyFix(idx);
            if (action === 'edit') editFix(idx);
            if (action === 'ignore') ignoreFix(idx);
        });
    });

    return card;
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

    var manualCount   = 0;
    var docLevelItems  = [];
    var paraLevelItems = [];

    currentIssues.forEach(function(issue, index) {
        if (issue.dismissed) return;

        var isAuthorQuery = (issue.rule_id === 'AUTHOR_QUERY');
        var isDocLevel    = !!issue.is_document_level || (issue.para_index !== undefined && issue.para_index < 0);

        if (!isAuthorQuery && !isDocLevel && !issue.original) return;

        var cat = (issue.category || '').toLowerCase();
        var isSpelling    = cat.includes('spelling');
        var isGrammar     = cat.includes('grammar');
        var isPunct       = cat.includes('punctuation') || cat.includes('typography');
        var isNumbers     = cat.includes('numbers') || cat.includes('units');
        var isSymbols     = cat.includes('symbols');
        var isStructure   = cat.includes('format') || cat.includes('struct') || cat.includes('dates') || cat.includes('metadata') || cat.includes('front');
        var isReferences  = cat.includes('references');
        var isWording     = cat.includes('word') || cat.includes('ai') || cat.includes('consistency');
        var isOther       = !isSpelling && !isGrammar && !isPunct && !isNumbers && !isSymbols && !isStructure && !isReferences && !isWording;

        var show = isAuthorQuery;
        if (!show) {
            if (isSpelling   && fSpelling)    show = true;
            if (isGrammar    && fGrammar)     show = true;
            if (isPunct      && fPunctuation) show = true;
            if (isNumbers    && fNumbers)     show = true;
            if (isSymbols    && fSymbols)     show = true;
            if (isStructure  && fStructure)   show = true;
            if (isReferences && fReferences)  show = true;
            if (isWording    && fWording)     show = true;
            if (isOther      && fWording)     show = true;
        }

        if (!show) return;

        if (isDocLevel) {
            docLevelItems.push({ issue: issue, index: index });
        } else {
            if (!issue.corrected) manualCount++;
            paraLevelItems.push({ issue: issue, index: index });
        }
    });

    var visibleCount = docLevelItems.length + paraLevelItems.length;

    // 1. Render Document-Level Section if any doc-level items
    if (docLevelItems.length > 0) {
        var docSection = document.createElement('div');
        docSection.className = 'doc-level-section';
        docSection.id = 'doc-level-section';
        docSection.innerHTML =
            '<div class="section-badge-header">' +
                '<span class="section-title">📄 Manuscript Metadata</span>' +
                '<span class="section-subtitle">' + docLevelItems.length + ' document-level finding' + (docLevelItems.length > 1 ? 's' : '') + '</span>' +
            '</div>';

        docLevelItems.forEach(function(item) {
            docSection.appendChild(createIssueCard(item.issue, item.index, true));
        });
        container.appendChild(docSection);
    }

    // 2. Render Paragraph-Level Section if any paragraph items
    if (paraLevelItems.length > 0) {
        var paraSection = document.createElement('div');
        paraSection.className = 'para-level-section';
        paraSection.id = 'para-level-section';

        paraLevelItems.forEach(function(item) {
            paraSection.appendChild(createIssueCard(item.issue, item.index, false));
        });
        container.appendChild(paraSection);
    }

    var activeTotal = currentIssues.filter(function(i) { return !i.dismissed; }).length;
    if (activeTotal > 0) {
        var statusMsg = 'Showing ' + visibleCount + ' of ' + activeTotal + ' issues.';
        if (manualCount > 0) statusMsg += ' (' + manualCount + ' need manual review)';
        setStatus(statusMsg);
    }

    if (visibleCount === 0 && activeTotal > 0) {
        container.innerHTML =
            '<div class="empty-state">' +
                '<div class="empty-state-icon">🎉</div>' +
                '<p>No issues match the selected filters.</p>' +
            '</div>';
    } else if (activeTotal === 0 && currentIssues.length > 0) {
        container.innerHTML =
            '<div class="empty-state">' +
                '<div class="empty-state-icon">🎉</div>' +
                '<p>All issues resolved or dismissed.</p>' +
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

// Helper to find exact range based on char_start index
async function findExactRange(context, para, issue) {
    if (!issue.nav_context) {
        // Fallback to original text if nav_context is missing
        var searchStr = issue.original;
        if (!searchStr || searchStr.trim() === '') return null;
        var sr = para.search(searchStr, { matchCase: true });
        sr.load('items');
        await context.sync();
        if (sr.items.length === 0) return null;
        if (sr.items.length === 1 || issue.char_start === undefined || issue.char_start < 0) {
            return sr.items[0];
        }
        var paraStart = para.getRange(Word.RangeLocation.start);
        var prefixRanges = [];
        for (var i = 0; i < sr.items.length; i++) {
            var prefix = sr.items[i].expandTo(paraStart);
            prefix.load('text');
            sr.items[i].load('text');
            prefixRanges.push(prefix);
        }
        await context.sync();
        
        var bestMatch = sr.items[0];
        var minDiff = 999999;
        for (var i = 0; i < sr.items.length; i++) {
            var computedOffset = prefixRanges[i].text.length - sr.items[i].text.length;
            var diff = Math.abs(computedOffset - issue.char_start);
            if (diff < minDiff) {
                minDiff = diff;
                bestMatch = sr.items[i];
            }
        }
        return bestMatch;
    }

    // New logic using nav_context
    var sr = para.search(issue.nav_context, { matchCase: true });
    sr.load('items');
    await context.sync();

    if (sr.items.length === 0) {
        return null;
    }

    var bestCtxMatch = sr.items[0];
    if (sr.items.length > 1 && issue.char_start >= 0 && issue.nav_offset >= 0) {
        // Find the correct nav_context occurrence
        var expectedCtxStart = issue.char_start - issue.nav_offset;
        var paraStart = para.getRange(Word.RangeLocation.start);
        var prefixRanges = [];
        for (var i = 0; i < sr.items.length; i++) {
            var prefix = sr.items[i].expandTo(paraStart);
            prefix.load('text');
            sr.items[i].load('text');
            prefixRanges.push(prefix);
        }
        await context.sync();

        var minDiff = 999999;
        for (var i = 0; i < sr.items.length; i++) {
            var computedOffset = prefixRanges[i].text.length - sr.items[i].text.length;
            var diff = Math.abs(computedOffset - expectedCtxStart);
            if (diff < minDiff) {
                minDiff = diff;
                bestCtxMatch = sr.items[i];
            }
        }
    }

    if (issue.original && issue.original.trim() !== '') {
        var innerSr = bestCtxMatch.search(issue.original, { matchCase: true });
        innerSr.load('items');
        await context.sync();
        if (innerSr.items.length > 0) {
            if (innerSr.items.length === 1) {
                return innerSr.items[0];
            }
            var ctxStart = bestCtxMatch.getRange(Word.RangeLocation.start);
            var innerPrefixes = [];
            for (var i = 0; i < innerSr.items.length; i++) {
                var prefix = innerSr.items[i].expandTo(ctxStart);
                prefix.load('text');
                innerSr.items[i].load('text');
                innerPrefixes.push(prefix);
            }
            await context.sync();
            
            var bestInner = innerSr.items[0];
            var innerMinDiff = 999999;
            for (var i = 0; i < innerSr.items.length; i++) {
                var computedOffset = innerPrefixes[i].text.length - innerSr.items[i].text.length;
                var diff = Math.abs(computedOffset - issue.nav_offset);
                if (diff < innerMinDiff) {
                    innerMinDiff = diff;
                    bestInner = innerSr.items[i];
                }
            }
            return bestInner;
        }
    }
    
    // Fall back to highlighting the context
    return bestCtxMatch;
}

// ── Navigate ─────────────────────────────────────────────
async function navigateToIssue(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    highlightActiveCard(index);
    try {
        await Word.run(async function(context) {
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('items');
            await context.sync();
            var idx = issue.global_para_index !== undefined ? issue.global_para_index : issue.para_index;
            if (idx < 0 || idx >= paragraphs.items.length) return;
            var para = paragraphs.items[idx];
            para.load('text');
            await context.sync();

            // Existence check: prefer nav_context (which is a longer anchor and survives
            // whitespace normalization); fall back to issue.original for backwards compat.
            var existsInPara = false;
            if (issue.nav_context && issue.nav_context.length > 3) {
                existsInPara = para.text.includes(issue.nav_context);
            }
            if (!existsInPara && issue.original && issue.original.trim() !== '') {
                existsInPara = para.text.includes(issue.original);
            }
            if (!existsInPara && issue.original) {
                // Last resort: normalised comparison (handles double-space issues)
                var normParaText  = para.text.replace(/\s+/g, ' ');
                var normOriginal  = issue.original.replace(/\s+/g, ' ');
                existsInPara = normParaText.includes(normOriginal);
            }
            if (!existsInPara && issue.original) {
                setStatus('⚠️ Cannot navigate — issue may have been resolved or the document has changed.');
                return;
            }

            if (!issue.original || issue.original.length > 250) {
                para.select();
            } else {
                var exactRange = await findExactRange(context, para, issue);
                if (exactRange) {
                    exactRange.select();
                } else {
                    // Final fallback: select the whole paragraph so the user can see the context
                    para.select();
                    setStatus('ℹ️ Navigated to paragraph — exact position could not be highlighted.');
                }
            }
            await context.sync();
        });
    } catch(e) {
        console.error('navigateToIssue error:', e);
        setStatus('⚠️ Navigation error: ' + (e.message || e));
    }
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
            var idx = issue.global_para_index !== undefined ? issue.global_para_index : issue.para_index;
            if (idx < 0 || idx >= paragraphs.items.length) return;
            var para = paragraphs.items[idx];
            para.load('text');
            await context.sync();

            // Verify existence before applying
            if (issue.original && !para.text.includes(issue.original)) {
                setStatus('Issue no longer exists in the document.');
                removeIssueCard(index);
                return;
            }

            if (issue.original.length > 250) {
                para.insertText(issue.corrected, Word.InsertLocation.replace);
                para.font.highlightColor = null;
            } else {
                var exactRange = await findExactRange(context, para, issue);
                if (exactRange) {
                    exactRange.insertText(issue.corrected, Word.InsertLocation.replace);
                    exactRange.font.highlightColor = null;
                } else {
                    // Fallback: replace using JS replace and clear highlight
                    var pText = para.text;
                    if (pText.includes(issue.original)) {
                        var newText = pText.replace(issue.original, issue.corrected);
                        para.insertText(newText, Word.InsertLocation.replace);
                    } else {
                        var reg = new RegExp(escapeRegExp(issue.original), 'i');
                        var newText = pText.replace(reg, issue.corrected);
                        para.insertText(newText, Word.InsertLocation.replace);
                    }
                    para.font.highlightColor = null;
                }
            }
            await context.sync();
        });
        issue.dismissed = true;
        logAudit(issue, 'ACCEPTED', issue.corrected);
        removeIssueCard(index);
        updateSummaryBar(currentIssues.filter(function(i) { return !i.dismissed; }));
    } catch(e) {
        console.error(e);
        setStatus('Error applying fix: ' + e.message);
    }
}

// ── Ignore Fix ───────────────────────────────────────────
function ignoreFix(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    issue.dismissed = true;
    var uid = getIssueUid(issue);
    dismissedIssueIds.add(uid);
    if (issue.is_document_level || (issue.para_index !== undefined && issue.para_index < 0)) {
        dismissedDocRules.add(issue.rule_id);
    }
    var idx = issue.global_para_index !== undefined ? issue.global_para_index : issue.para_index;
    if (idx !== undefined && idx >= 0) {
        Word.run(async function(context) {
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('items');
            await context.sync();
            if (idx >= paragraphs.items.length) return;
            var para = paragraphs.items[idx];
            if (issue.original && issue.original.length > 250) {
                para.font.highlightColor = null;
            } else if (issue.original) {
                var sr = para.search(issue.original, { matchCase: true });
                sr.load('items');
                await context.sync();
                if (sr.items.length > 0) {
                    for (var j = 0; j < sr.items.length; j++) sr.items[j].font.highlightColor = null;
                } else {
                    para.font.highlightColor = null;
                }
            }
            await context.sync();
        }).catch(console.error);
    }
    logAudit(issue, 'IGNORED', '');
    removeIssueCard(index);
    updateSummaryBar(currentIssues.filter(function(i) { return !i.dismissed; }));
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
        if (!currentIssues[i].dismissed && currentIssues[i].corrected && document.getElementById('issue-' + i)) {
            fixable.push({ index: i, issue: currentIssues[i] });
        }
    }

    var manualOnly = currentIssues.filter(function(iss) { return !iss.dismissed && !iss.corrected; }).length;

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
                var pidx = f.issue.global_para_index !== undefined ? f.issue.global_para_index : f.issue.para_index;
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
                para.load('text');
                await context.sync();

                for (var k = 0; k < fixes.length; k++) {
                    var issue = fixes[k].issue;
                    if (issue.original && !para.text.includes(issue.original)) {
                        continue;
                    }
                    applied++;
                    showLoader('Applying fix ' + applied + ' of ' + total + '…');

                    if (issue.original.length > 250) {
                        para.insertText(issue.corrected, Word.InsertLocation.replace);
                        para.font.highlightColor = null;
                    } else {
                        var exactRange = await findExactRange(context, para, issue);
                        if (exactRange) {
                            exactRange.insertText(issue.corrected, Word.InsertLocation.replace);
                            exactRange.font.highlightColor = null;
                        }
                    }
                }
            }

            await context.sync();
        });

        // Log audit + remove cards for all fixed issues
        fixable.forEach(function(f) {
            f.issue.dismissed = true;
            logAudit(f.issue, 'ACCEPTED', f.issue.corrected);
            removeIssueCard(f.index);
        });
        updateSummaryBar(currentIssues.filter(function(i) { return !i.dismissed; }));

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
        setTimeout(function() {
            if (card.parentNode) {
                var parent = card.parentNode;
                parent.removeChild(card);
                if (parent.id === 'doc-level-section' && parent.querySelectorAll('.issue-card').length === 0) {
                    parent.remove();
                }
                if (parent.id === 'para-level-section' && parent.querySelectorAll('.issue-card').length === 0) {
                    parent.remove();
                }
                var remaining = currentIssues.filter(function(i) { return !i.dismissed; }).length;
                if (remaining === 0) {
                    var container = document.getElementById('issues-container');
                    if (container && container.querySelectorAll('.issue-card').length === 0) {
                        container.innerHTML =
                            '<div class="empty-state">' +
                                '<div class="empty-state-icon">🎉</div>' +
                                '<p>All issues resolved or dismissed.</p>' +
                            '</div>';
                    }
                }
            }
        }, 220);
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

// Global scope mapping for inline onchange attributes
window.setProfile = setProfile;
window.setLanguage = setLanguage;
