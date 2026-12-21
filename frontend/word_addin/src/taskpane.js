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

// Explicit Analysis Scope and Document Validation Status Tracking
let currentAnalysisScope   = 'none'; // 'none' | 'selection' | 'full_document'
let docValidationStatus    = 'none'; // 'none' | 'pending' | 'validated' | 'stale'
let lastValidatedDocLength = 0;
let lastValidatedDocHash   = '';

let currentSessionId      = '';

function getOrCreateSessionId() {
    if (!currentSessionId) {
        currentSessionId = 'sess_' + Date.now() + '_' + Math.random().toString(36).substr(2, 8);
    }
    return currentSessionId;
}

function isPendingValidationIssue(issue) {
    if (!issue) return false;
    return !!(
        issue.is_provisional ||
        issue.validation_outcome === 'pending_document_validation' ||
        issue.classification === 'PENDING_DOCUMENT_VALIDATION'
    );
}

function isNeedsReviewIssue(issue) {
    if (!issue) return false;
    return !!(
        issue.classification === 'NEEDS_REVIEW' ||
        issue.validation_outcome === 'needs_review' ||
        issue.classification === 'AMBIGUOUS' ||
        issue.validation_outcome === 'ambiguous'
    );
}

function computeDocFingerprint(txt) {
    if (!txt) return '';
    var hash = 0;
    for (var i = 0; i < txt.length; i++) {
        var char = txt.charCodeAt(i);
        hash = ((hash << 5) - hash) + char;
        hash |= 0;
    }
    return String(hash);
}

function getIssueUid(issue) {
    if (!issue) return '';
    return (issue.rule_id || '') + '::' + (issue.para_index !== undefined ? issue.para_index : -1) + '::' + (issue.original || '') + '::' + (issue.message || '');
}

function getIssueDedupKey(issue) {
    if (!issue) return '';
    var gIdx = issue.global_para_index !== undefined ? issue.global_para_index : (issue.para_index !== undefined ? issue.para_index : -1);
    var start = (issue.char_start !== undefined && issue.char_start >= 0) ? issue.char_start : 0;
    return (issue.rule_id || '') + '::' + gIdx + '::' + (issue.original || '') + '::' + start;
}

function normalizeDocText(str) {
    if (!str) return '';
    return str
        .replace(/[\u201C\u201D\u201E\u201F\u2033\u2036]/g, '"') // Curly double quotes
        .replace(/[\u2018\u2019\u201A\u201B\u2032\u2035]/g, "'") // Curly single quotes / apostrophes
        .replace(/[\u2013\u2014\u2011\u2012\u2212]/g, '-')        // En/em/non-breaking dashes
        .replace(/[\u00A0\u2007\u202F\uFEFF]/g, ' ')               // Non-breaking spaces
        .replace(/[\r\n\s]+/g, ' ')
        .trim();
}

function normalizeText(txt) {
    return normalizeDocText(txt);
}

function escapeRegExp(string) {
    return string.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// ── Category & Status Classification ──────────────────────
var selectedCategory = 'all'; // 'all' | 'spelling' | 'grammar' | 'punctuation' | 'style' | 'formatting' | 'references' | 'other'
var selectedStatus   = 'active'; // 'active' | 'pending_validation' | 'needs_review' | 'resolved' | 'dismissed' | 'all'
var searchKeyword    = '';

try {
    var _savedCat = localStorage.getItem('selected_category_filter');
    if (_savedCat) selectedCategory = _savedCat;
    var _savedStat = localStorage.getItem('selected_status_filter');
    if (_savedStat) selectedStatus = _savedStat;
} catch(e) {}

function toggleConfigDrawer() {
    var drawer = document.getElementById('config-drawer');
    var btn = document.getElementById('btn-toggle-config');
    if (!drawer) return;
    var isCollapsed = drawer.classList.toggle('collapsed');
    if (btn) btn.classList.toggle('active', !isCollapsed);
    try {
        localStorage.setItem('config_drawer_collapsed', isCollapsed ? 'true' : 'false');
    } catch(e) {}
}

function initConfigDrawer() {
    try {
        var drawer = document.getElementById('config-drawer');
        var btn = document.getElementById('btn-toggle-config');
        var isCollapsed = localStorage.getItem('config_drawer_collapsed') === 'true';
        if (drawer) {
            drawer.classList.toggle('collapsed', isCollapsed);
        }
        if (btn) {
            btn.classList.toggle('active', !isCollapsed);
        }
    } catch(e) {}
}

function handleFilterSearch(val) {
    searchKeyword = (val || '').toLowerCase().trim();
    renderIssues();
}

function clearSearchFilter() {
    var inp = document.getElementById('filter-search-input');
    if (inp) inp.value = '';
    searchKeyword = '';
    renderIssues();
}

function selectCategoryFilter(type) {
    selectedCategory = type || 'all';
    window.selectedCategory = selectedCategory;
    try {
        localStorage.setItem('selected_category_filter', selectedCategory);
    } catch(e) {}

    var chips = document.querySelectorAll('#type-filter-grid .check-chip');
    chips.forEach(function(chip) {
        var chipType = chip.getAttribute('data-type');
        chip.classList.toggle('active', chipType === selectedCategory);
    });

    renderIssues();
}

function selectStatusFilter(status) {
    selectedStatus = status || 'active';
    window.selectedStatus = selectedStatus;
    try {
        localStorage.setItem('selected_status_filter', selectedStatus);
    } catch(e) {}

    var pills = document.querySelectorAll('.status-filter-row .status-pill');
    pills.forEach(function(pill) {
        var pillStatus = pill.getAttribute('data-status');
        pill.classList.toggle('active', pillStatus === selectedStatus);
    });

    updateCategoryCounts();
    renderIssues();
}

window.toggleConfigDrawer = toggleConfigDrawer;
window.initConfigDrawer = initConfigDrawer;
window.handleFilterSearch = handleFilterSearch;
window.clearSearchFilter = clearSearchFilter;
window.selectCategoryFilter = selectCategoryFilter;
window.selectStatusFilter = selectStatusFilter;
window.selectedCategory = selectedCategory;
window.selectedStatus = selectedStatus;

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initConfigDrawer);
} else {
    initConfigDrawer();
}

function getIssueStatus(issue) {
    if (!issue) return 'active';
    if (issue.dismissed || issue.status === 'dismissed' || issue.status === 'Dismissed') return 'dismissed';
    if (issue.resolved || issue.status === 'resolved' || issue.status === 'Resolved') return 'resolved';
    if (issue.status === 'pending_validation' || issue.status === 'Pending Validation' || isPendingValidationIssue(issue)) return 'pending_validation';
    if (issue.status === 'needs_review' || issue.status === 'Needs Review' || isNeedsReviewIssue(issue)) return 'needs_review';
    return 'active';
}

function getIssueCategoryKey(issue) {
    if (!issue) return 'other';
    var cat = (issue.category || '').toLowerCase();
    var rule = (issue.rule_id || '').toUpperCase();
    
    if (cat.includes('spell') || rule.startsWith('SPELL_') || rule.includes('SPELL')) return 'spelling';
    if (cat.includes('gramm') || rule.startsWith('GRAM_') || rule.includes('GRAM')) return 'grammar';
    if (cat.includes('punct') || cat.includes('typo') || rule.startsWith('PUNCT_') || rule.includes('PUNCT')) return 'punctuation';
    if (cat.includes('style') || cat.includes('word') || cat.includes('clarity') || cat.includes('consist') || cat.includes('ai') || rule.startsWith('STYLE_') || rule.startsWith('WORD_')) return 'style';
    if (cat.includes('format') || cat.includes('struct') || cat.includes('date') || cat.includes('meta') || cat.includes('front') || cat.includes('back') || rule.startsWith('STRUCT_') || rule.startsWith('FMT_') || rule === 'MISSING_AFFILIATION') return 'formatting';
    if (cat.includes('ref') || cat.includes('citat') || rule.startsWith('REF_') || rule === 'MISSING_REFERENCE_INFORMATION' || rule === 'CE_REFERENCE_INTEGRITY_001' || rule.includes('AUTHOR_DATE')) return 'references';
    return 'other';
}

// ── Canonical Issue Store (Single Source of Truth) ───────
function CanonicalIssueStore() {
    this.issues = new Map(); // canonicalKey -> issue object
    this.persistedDecisions = new Map(); // canonicalKey -> { status, resolved_by, timestamp }
    this.storageKeyPrefix = 'canonical_store_';
}

CanonicalIssueStore.prototype.getIssueKey = function(issue) {
    if (!issue) return '';
    var isDocLevel = !!issue.is_document_level || (issue.para_index !== undefined && issue.para_index < 0);
    if (isDocLevel) {
        return 'doc::' + (issue.rule_id || '') + '::' + (issue.original || '').trim() + '::' + (issue.message || '').trim();
    }
    var gIdx = issue.global_para_index !== undefined ? issue.global_para_index : (issue.para_index !== undefined ? issue.para_index : 0);
    var start = (issue.char_start !== undefined && issue.char_start >= 0) ? issue.char_start : (issue.nav_offset !== undefined && issue.nav_offset >= 0 ? issue.nav_offset : 0);
    var orig = (issue.original || '').trim();
    var rule = (issue.rule_id || '').trim();

    // Normalize citation rule IDs so lifecycle transitions (provisional -> confirmed missing / resolved) update the same canonical entry
    var citationRules = ['REF_CITATION_EXTRACT', 'REF_CITATION_MISSING', 'REF_CITATION_RESOLVED', 'MISSING_REFERENCE_INFORMATION', 'CE_REFERENCE_INTEGRITY_001', 'JSD_REF_AUTHOR_DATE_APA7', 'REF_AUTHOR_DATE_APA7'];
    if (citationRules.indexOf(rule) !== -1 || (issue.category === 'References' && /^\(?[A-Za-z]+[,\s]+\d{4}\)?$/.test(orig))) {
        rule = 'CITATION_REF';
    }

    var contextAnchor = (start === 0 && issue.nav_context) ? ('::' + issue.nav_context.substring(0, 15).replace(/\s+/g, '_')) : '';
    return 'para::' + gIdx + '::' + start + '::' + rule + '::' + orig + contextAnchor;
};

CanonicalIssueStore.prototype.getAllIssues = function() {
    return Array.from(this.issues.values());
};

CanonicalIssueStore.prototype.getIssue = function(key) {
    return this.issues.get(key);
};

CanonicalIssueStore.prototype.setIssueStatus = function(key, newStatus, meta) {
    var issue = this.issues.get(key);
    if (!issue) return;
    issue.status = newStatus;
    issue.dismissed = (newStatus === 'dismissed');
    issue.resolved = (newStatus === 'resolved');
    if (newStatus === 'resolved') {
        issue.resolved_by = (meta && meta.resolved_by) || 'user_manual';
    } else if (newStatus === 'dismissed') {
        issue.resolved_by = (meta && meta.resolved_by) || 'user_dismissed';
    } else {
        issue.resolved_by = null;
    }
    this.persistedDecisions.set(key, {
        status: newStatus,
        resolved_by: issue.resolved_by,
        timestamp: Date.now()
    });
    this.saveToStorage();
};

function isLikelyReferenceEntry(text) {
    if (!text || text.length < 15) return false;
    var t = text.trim();
    var isApa = /^[A-Z][a-zA-Z\s\-\.]*,\s*[A-Z\.\s]+.*\(?\d{4}\)?/i.test(t);
    var isNumbered = /^(?:\[\d+\]|\d+\.)\s+[A-Z]/i.test(t);
    var hasRefMetadata = /\b(vol\.?|pp\.?|doi\.org|isbn|journal|proceedings|press|in:\s)/i.test(t) && /\b(19\d\d|20\d\d)\b/.test(t);
    return isNumbered || (hasRefMetadata && (isApa || t.length > 40));
}

CanonicalIssueStore.prototype.autoResolveMatchingCitations = function(refEntries) {
    var self = this;
    if (!refEntries || refEntries.length === 0) return;

    self.issues.forEach(function(issue, key) {
        if (issue.status === 'pending_validation' || isPendingValidationIssue(issue)) {
            var issueGIdx = issue.global_para_index !== undefined ? issue.global_para_index : issue.para_index;
            var orig = (issue.original || '').trim();
            var matchYear = orig.match(/\b(19\d\d|20\d\d)\b/);
            var matchAuthor = orig.replace(/[\(\)\[\],]/g, '').replace(/\b(19\d\d|20\d\d)\b/g, '').replace(/\bet al\.?\b/i, '').trim();

            var matched = false;
            for (var r = 0; r < refEntries.length; r++) {
                var rEntry = refEntries[r];
                var rText = typeof rEntry === 'string' ? rEntry : (rEntry.text || '');
                var rGIdx = (typeof rEntry === 'object' && rEntry.globalIndex !== undefined) ? rEntry.globalIndex : -999;

                // A citation cannot resolve against its own paragraph
                if (rGIdx !== -999 && issueGIdx !== undefined && rGIdx === issueGIdx) {
                    continue;
                }

                if (matchYear && matchAuthor && matchAuthor.length >= 2) {
                    var authorPart = matchAuthor.split(/\s+/)[0];
                    if (rText.includes(authorPart) && rText.includes(matchYear[1])) {
                        matched = true;
                        break;
                    }
                } else if (orig.length >= 4 && rText.includes(orig.replace(/[\(\)]/g, ''))) {
                    matched = true;
                    break;
                }
            }

            if (matched) {
                issue.status = 'resolved';
                issue.resolved = true;
                issue.resolved_by = 'reference_matched';
                issue.message = "Reference matched: Validated against reference entry in manuscript.";
                self.persistedDecisions.set(key, {
                    status: 'resolved',
                    resolved_by: 'reference_matched',
                    timestamp: Date.now()
                });
            }
        }
    });
};

CanonicalIssueStore.prototype.addOrUpdateSelection = function(newIssues, analyzedGlobalIndices, rawParagraphTexts) {
    var self = this;
    analyzedGlobalIndices = analyzedGlobalIndices || [];
    var analyzedSet = new Set(analyzedGlobalIndices);

    // 1. Collect reference texts from raw paragraphs and incoming issues
    var refEntries = [];
    if (rawParagraphTexts && Array.isArray(rawParagraphTexts)) {
        rawParagraphTexts.forEach(function(pt, idx) {
            var ptGIdx = (analyzedGlobalIndices && analyzedGlobalIndices[idx] !== undefined) ? analyzedGlobalIndices[idx] : -999;
            if (isLikelyReferenceEntry(pt)) {
                refEntries.push({ text: pt, globalIndex: ptGIdx });
            }
        });
    }
    (newIssues || []).forEach(function(iss) {
        if (iss.rule_id === 'REF_CITATION_RESOLVED' || iss.rule_id === 'REF_ENTRY') {
            if (iss.original) refEntries.push({ text: iss.original, globalIndex: iss.global_para_index });
        }
    });

    // 2. Index incoming issues by canonical key
    var incomingKeys = new Set();
    var preparedNewIssues = [];

    (newIssues || []).forEach(function(issue) {
        var key = self.getIssueKey(issue);
        issue.canonicalKey = key;
        incomingKeys.add(key);
        preparedNewIssues.push(issue);
    });

    // 3. In analyzed paragraphs:
    // Any existing active/pending issue that is no longer returned was fixed by user edits.
    var selProfileKey = (window.currentProfile || (typeof currentProfile !== 'undefined' ? currentProfile : '')).toLowerCase();
    var isSelUniSC = selProfileKey.indexOf('unisc') !== -1;
    var selKeysToDelete = [];

    self.issues.forEach(function(existingIssue, key) {
        var gIdx = existingIssue.global_para_index !== undefined ? existingIssue.global_para_index : existingIssue.para_index;
        if (isSelUniSC && existingIssue.rule_id === 'SPACING_MULTIPLE') {
            selKeysToDelete.push(key);
        } else if (analyzedSet.has(gIdx) && !incomingKeys.has(key)) {
            if (existingIssue.status === 'active' || existingIssue.status === 'pending_validation') {
                existingIssue.status = 'resolved';
                existingIssue.resolved = true;
                existingIssue.resolved_by = 'text_edited';
            }
        }
    });

    selKeysToDelete.forEach(function(k) {
        self.issues.delete(k);
        self.persistedDecisions.delete(k);
    });

    // 4. Merge incoming issues into store, preserving user decisions
    preparedNewIssues.forEach(function(incoming) {
        var key = incoming.canonicalKey;
        var existing = self.issues.get(key);
        var persisted = self.persistedDecisions.get(key);

        if (persisted && (persisted.status === 'dismissed' || persisted.status === 'resolved')) {
            incoming.status = persisted.status;
            incoming.dismissed = (persisted.status === 'dismissed');
            incoming.resolved = (persisted.status === 'resolved');
            incoming.resolved_by = persisted.resolved_by || 'user_manual';
        } else if (existing && (existing.status === 'dismissed' || existing.status === 'resolved')) {
            incoming.status = existing.status;
            incoming.dismissed = existing.dismissed;
            incoming.resolved = existing.resolved;
            incoming.resolved_by = existing.resolved_by;
        } else {
            if (incoming.status === 'Resolved' || incoming.validation_outcome === 'matched' || incoming.rule_id === 'REF_CITATION_RESOLVED') {
                incoming.status = 'resolved';
                incoming.resolved = true;
                incoming.resolved_by = 'reference_matched';
            } else if (isPendingValidationIssue(incoming)) {
                incoming.status = 'pending_validation';
            } else if (isNeedsReviewIssue(incoming)) {
                incoming.status = 'needs_review';
            } else {
                incoming.status = 'active';
            }
        }

        self.issues.set(key, incoming);
    });

    // 5. Match pending citations against discovered reference entries
    if (refEntries.length > 0) {
        self.autoResolveMatchingCitations(refEntries);
    }

    self.saveToStorage();
    return self.getAllIssues();
};

CanonicalIssueStore.prototype.reconcileFullDocument = function(docIssues) {
    var self = this;
    var incomingKeys = new Set();
    var incomingList = docIssues || [];

    incomingList.forEach(function(issue) {
        var key = self.getIssueKey(issue);
        issue.canonicalKey = key;
        incomingKeys.add(key);

        var persisted = self.persistedDecisions.get(key);
        var existing = self.issues.get(key);

        if (persisted && (persisted.status === 'dismissed' || persisted.status === 'resolved')) {
            issue.status = persisted.status;
            issue.dismissed = (persisted.status === 'dismissed');
            issue.resolved = (persisted.status === 'resolved');
            issue.resolved_by = persisted.resolved_by || 'user_manual';
        } else if (existing && (existing.status === 'dismissed' || existing.status === 'resolved')) {
            issue.status = existing.status;
            issue.dismissed = existing.dismissed;
            issue.resolved = existing.resolved;
            issue.resolved_by = existing.resolved_by;
        } else {
            if (issue.rule_id === 'REF_CITATION_MISSING' || issue.validation_outcome === 'confirmed_missing') {
                issue.status = 'confirmed_missing';
                issue.severity = 'Error';
            } else if (isPendingValidationIssue(issue)) {
                // In full document validation, unreferenced citations are confirmed missing
                issue.status = 'confirmed_missing';
                issue.severity = 'Error';
                issue.rule_id = 'REF_CITATION_MISSING';
                issue.message = "Confirmed missing reference: No matching entry found in reference list for '" + (issue.original || '') + "'.";
            } else if (isNeedsReviewIssue(issue)) {
                issue.status = 'needs_review';
            } else if (issue.status === 'Resolved' || issue.validation_outcome === 'matched' || issue.rule_id === 'REF_CITATION_RESOLVED') {
                issue.status = 'resolved';
                issue.resolved = true;
                issue.resolved_by = 'reference_matched';
            } else {
                issue.status = 'active';
            }
        }
        self.issues.set(key, issue);
    });

    // Reconcile previous selection findings:
    var fullProfileKey = (window.currentProfile || (typeof currentProfile !== 'undefined' ? currentProfile : '')).toLowerCase();
    var isFullUniSC = fullProfileKey.indexOf('unisc') !== -1;
    var keysToDelete = [];

    self.issues.forEach(function(existingIssue, key) {
        if (!incomingKeys.has(key)) {
            // If the rule is disabled/obsolete for this profile (e.g. SPACING_MULTIPLE for UniSC),
            // remove it completely from the store instead of retaining as resolved/stale.
            if (isFullUniSC && existingIssue.rule_id === 'SPACING_MULTIPLE') {
                keysToDelete.push(key);
            } else if (existingIssue.status === 'pending_validation') {
                existingIssue.status = 'confirmed_missing';
                existingIssue.severity = 'Error';
                existingIssue.rule_id = 'REF_CITATION_MISSING';
                existingIssue.message = "Confirmed missing reference: No matching entry found in reference list for '" + (existingIssue.original || '') + "'.";
            } else if (existingIssue.status === 'active') {
                existingIssue.status = 'resolved';
                existingIssue.resolved = true;
                existingIssue.resolved_by = 'document_clean';
            }
        } else if (isFullUniSC && existingIssue.rule_id === 'SPACING_MULTIPLE') {
            keysToDelete.push(key);
        }
    });

    keysToDelete.forEach(function(k) {
        self.issues.delete(k);
        self.persistedDecisions.delete(k);
    });

    self.saveToStorage();
    return self.getAllIssues();
};

CanonicalIssueStore.prototype.getCounts = function(statusScope) {
    if (!statusScope) statusScope = (typeof selectedStatus !== 'undefined' ? selectedStatus : 'active');

    var counts = {
        totalAll: this.issues.size,
        totalActive: 0,
        errors: 0,
        warnings: 0,
        pending: 0,
        confirmedMissing: 0,
        needsReview: 0,
        resolved: 0,
        dismissed: 0,
        statuses: {
            active: 0,
            pending_validation: 0,
            needs_review: 0,
            resolved: 0,
            dismissed: 0,
            all: this.issues.size
        },
        categories: {
            all: 0,
            spelling: 0,
            grammar: 0,
            punctuation: 0,
            style: 0,
            formatting: 0,
            references: 0,
            other: 0,
            // Backwards-compatible aliases:
            wording: 0,
            structure: 0,
            numbers: 0,
            symbols: 0
        }
    };

    var self = this;
    this.issues.forEach(function(issue) {
        var status = getIssueStatus(issue);
        var sev = (issue.severity || 'warning').toLowerCase();
        var catKey = getIssueCategoryKey(issue);

        // Status counts across all categories
        if (status === 'dismissed') {
            counts.dismissed++;
            counts.statuses.dismissed++;
        } else if (status === 'resolved') {
            counts.resolved++;
            counts.statuses.resolved++;
        } else if (status === 'pending_validation') {
            counts.pending++;
            counts.statuses.pending_validation++;
            counts.totalActive++;
        } else if (status === 'needs_review') {
            counts.needsReview++;
            counts.statuses.needs_review++;
            counts.totalActive++;
            counts.warnings++;
        } else {
            counts.statuses.active++;
            counts.totalActive++;
            if (status === 'confirmed_missing' || sev === 'error') {
                if (status === 'confirmed_missing') counts.confirmedMissing++;
                counts.errors++;
            } else {
                counts.warnings++;
            }
        }

        // Category counts: conditioned on statusScope
        var matchesStatus = false;
        if (statusScope === 'all') {
            matchesStatus = true;
        } else if (statusScope === 'active') {
            matchesStatus = (status !== 'resolved' && status !== 'dismissed');
        } else {
            matchesStatus = (status === statusScope);
        }

        if (matchesStatus) {
            counts.categories.all++;
            if (counts.categories[catKey] !== undefined) {
                counts.categories[catKey]++;
            } else {
                counts.categories.other++;
            }
        }
    });

    counts.categories.wording = counts.categories.style;
    counts.categories.structure = counts.categories.formatting;
    counts.categories.numbers = counts.categories.other;
    counts.categories.symbols = counts.categories.other;

    return counts;
};

CanonicalIssueStore.prototype.getFilteredIssues = function(catFilter, statusFilter) {
    catFilter = catFilter || (typeof selectedCategory !== 'undefined' ? selectedCategory : 'all');
    statusFilter = statusFilter || (typeof selectedStatus !== 'undefined' ? selectedStatus : 'active');
    var results = [];

    this.issues.forEach(function(issue) {
        var status = getIssueStatus(issue);
        var catKey = getIssueCategoryKey(issue);

        // Status filter check
        if (statusFilter !== 'all') {
            if (statusFilter === 'active') {
                if (status === 'resolved' || status === 'dismissed') return;
            } else {
                if (status !== statusFilter) return;
            }
        }

        // Category filter check
        if (catFilter !== 'all' && catKey !== catFilter) {
            return;
        }

        results.push(issue);
    });

    return results;
};

CanonicalIssueStore.prototype.saveToStorage = function() {
    try {
        var profileKey = window.currentProfile || (typeof currentProfile !== 'undefined' ? currentProfile : 'default');
        var data = {
            persistedDecisions: Array.from(this.persistedDecisions.entries()),
            issues: Array.from(this.issues.entries())
        };
        localStorage.setItem(this.storageKeyPrefix + profileKey, JSON.stringify(data));
    } catch(e) {}
};

CanonicalIssueStore.prototype.loadFromStorage = function() {
    try {
        var profileKey = window.currentProfile || (typeof currentProfile !== 'undefined' ? currentProfile : 'default');
        var raw = localStorage.getItem(this.storageKeyPrefix + profileKey);
        if (raw) {
            var data = JSON.parse(raw);
            if (data.persistedDecisions) {
                this.persistedDecisions = new Map(data.persistedDecisions);
            } else {
                this.persistedDecisions = new Map();
            }
            if (data.issues) {
                this.issues = new Map(data.issues);
            } else {
                this.issues = new Map();
            }
            // Purge obsolete rules for the current profile from loaded storage
            if (profileKey.toLowerCase().indexOf('unisc') !== -1) {
                var self = this;
                var toDelete = [];
                this.issues.forEach(function(iss, k) {
                    if (iss.rule_id === 'SPACING_MULTIPLE') {
                        toDelete.push(k);
                    }
                });
                toDelete.forEach(function(k) {
                    self.issues.delete(k);
                    self.persistedDecisions.delete(k);
                });
            }
        } else {
            // Profile has no saved findings; clear in-memory maps to prevent cross-profile bleed
            this.issues = new Map();
            this.persistedDecisions = new Map();
        }
    } catch(e) {}
};

CanonicalIssueStore.prototype.clear = function() {
    this.issues.clear();
    this.saveToStorage();
};

let canonicalIssueStore = new CanonicalIssueStore();
window.canonicalIssueStore = canonicalIssueStore;
window.issueStore = canonicalIssueStore;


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
fetch('../config.json?t=' + Date.now(), { cache: 'no-store' })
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
Office.initialize = function(reason) {
    // Called by native Word desktop host runtime
};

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
    var btnAnalyzeSelection = document.getElementById('btn-analyze-selection');
    var btnAcceptAll = document.getElementById('btn-accept-all');
    var btnClear     = document.getElementById('btn-clear');

    if (btnAnalyze)   btnAnalyze.addEventListener('click', analyzeEntireDocument);
    if (btnAnalyzeSelection) btnAnalyzeSelection.addEventListener('click', analyzeSelection);
    if (btnAcceptAll) btnAcceptAll.addEventListener('click', acceptAll);
    var btnEquations = document.getElementById('btn-equations');
    if (btnEquations)  btnEquations.addEventListener('click', checkEquations);
    var btnFormatting = document.getElementById('btn-formatting');
    if (btnFormatting) btnFormatting.addEventListener('click', checkFormatting);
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

    // Wire up category chips
    var chips = document.querySelectorAll('#type-filter-grid .check-chip');
    chips.forEach(function(chip) {
        var chipType = chip.getAttribute('data-type');
        chip.classList.toggle('active', chipType === selectedCategory);
        chip.addEventListener('click', function(e) {
            if (chipType) selectCategoryFilter(chipType);
        });
    });

    // Wire up status pills
    var pills = document.querySelectorAll('.status-filter-row .status-pill');
    pills.forEach(function(pill) {
        var pillStat = pill.getAttribute('data-status');
        pill.classList.toggle('active', pillStat === selectedStatus);
        pill.addEventListener('click', function(e) {
            if (pillStat) selectStatusFilter(pillStat);
        });
    });

    // Wire up summary chips to filter by status
    var sumTotal = document.getElementById('sum-total');
    if (sumTotal) sumTotal.addEventListener('click', function() { selectStatusFilter('active'); });
    var sumPending = document.getElementById('sum-pending');
    if (sumPending) sumPending.addEventListener('click', function() { selectStatusFilter('pending_validation'); });
    var sumReview = document.getElementById('sum-review');
    if (sumReview) sumReview.addEventListener('click', function() { selectStatusFilter('needs_review'); });
    var sumResolved = document.getElementById('sum-resolved');
    if (sumResolved) sumResolved.addEventListener('click', function() { selectStatusFilter('resolved'); });
    var sumDismissed = document.getElementById('sum-dismissed');
    if (sumDismissed) sumDismissed.addEventListener('click', function() { selectStatusFilter('dismissed'); });

    initConfigDrawer();
    canonicalIssueStore.loadFromStorage();
    syncIssuesFromStore();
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

// Pause / stop for a full-document analysis; both take effect between batches.
var analysisCtl = { paused: false, stopped: false, abort: null };

function setPauseButton() {
    var pb = document.getElementById('btn-pause');
    if (pb) pb.textContent = analysisCtl.paused ? '▶ Resume' : '⏸ Pause';
}

function pauseResumeAnalysis() {
    analysisCtl.paused = !analysisCtl.paused;
    if (analysisCtl.paused) analysisTiming.pauseAt = Date.now();
    else if (analysisTiming.pauseAt) { analysisTiming.pausedMs += Date.now() - analysisTiming.pauseAt; analysisTiming.pauseAt = 0; }
    setPauseButton();
    var t = document.getElementById('loader-text');
    if (t && analysisCtl.paused) t.textContent = 'Paused — finishing the current batch, then waiting…';
}

function stopAnalysis() {
    analysisCtl.stopped = true;
    analysisCtl.paused = false;
    try { if (analysisCtl.abort) analysisCtl.abort.abort(); } catch (e) { /* already finished */ }
    analysisTiming.pauseAt = 0;
    setPauseButton();
    var t = document.getElementById('loader-text');
    if (t) t.textContent = 'Stopping…';
}

async function waitWhilePaused() {
    while (analysisCtl.paused && !analysisCtl.stopped) {
        await new Promise(function(r) { setTimeout(r, 300); });
    }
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
            'en-AU':        '🇦🇺 Australian (Macquarie)',
            'en-US':        '🇺🇸 American (Merriam-Webster)'
        };
        display.textContent = labelMap[lang] || lang;
    }
    try {
        localStorage.setItem('selected_language', lang);
    } catch(e) {}
}

function setProfile(profile) {
    currentProfile = profile;
    window.currentProfile = profile;
    startWileyTracking();
    
    var langMap = {
        'sage_india.json':      'en-GB',
        'jsd.json':             'en-GB-oxford',
        'unisc_risepoint.json': 'en-AU',
        'wiley.json':           'en-US'
    };
    var targetLang = langMap[profile] || 'en-GB';
    setLanguage(targetLang);
    
    var subtitle = document.getElementById('header-profile-subtitle');
    if (subtitle) {
        var subtitleMap = {
            'sage_india.json':      'SI Style Guide Copyeditor',
            'jsd.json':             'Journal of Surgical Dermatology (JSD) Copyeditor',
            'unisc_risepoint.json': 'UniSC / Risepoint Copyeditor',
            'wiley.json':           'Wiley (ACT) Copyeditor'
        };
        subtitle.textContent = subtitleMap[profile] || 'SI Style Guide Copyeditor';
    }
    var btnEquations = document.getElementById('btn-equations');
    if (btnEquations) btnEquations.style.display = isWiley() ? '' : 'none';
    var btnFormatting = document.getElementById('btn-formatting');
    if (btnFormatting) btnFormatting.style.display = isWiley() ? '' : 'none';
    clearReview();
    var select = document.getElementById('profile-select');
    if (select && select.value !== profile) {
        select.value = profile;
    }
    try {
        localStorage.setItem('selected_profile', profile);
    } catch(e) {}
    canonicalIssueStore.loadFromStorage();
    syncIssuesFromStore();
}

function saveApiKey(val) {
    geminiApiKey = val;
    try {
        localStorage.setItem('gemini_api_key', val);
    } catch(e) {}
}

// ── Clear ────────────────────────────────────────────────
function clearAll() {
    clearReview();
    canonicalIssueStore.clear();
    currentSessionId = '';
    activeCardIndex = -1;
    var searchInput = document.getElementById('filter-search-input');
    if (searchInput) searchInput.value = '';
    searchKeyword = '';
    syncIssuesFromStore();
    setStatus('Configure checks above, then click Analyze Entire Document.');

    // Clear highlights from the document
    if (!isWiley()) Word.run(async function(context) {
        var paragraphs = context.document.body.paragraphs;
        paragraphs.load('text');
        await context.sync();
        for (var i = 0; i < paragraphs.items.length; i++) {
            paragraphs.items[i].font.highlightColor = null;
        }
        await context.sync();
    }).catch(console.error);
}

// ── Analyze ──────────────────────────────────────────────
// ── Safe Batching & Standard-Agnostic Orchestration ──────
function getStandardDisplayName(profile) {
    var map = {
        'sage_india.json': 'Sage India',
        'jsd.json': 'Journal of Surgical Dermatology',
        'unisc_risepoint.json': 'UniSC / Risepoint',
        'wiley.json': 'Wiley'
    };
    return map[profile] || (profile ? profile.replace('.json', '') : 'Journal Standard');
}

var analysisTiming = { start: 0, pausedMs: 0, pauseAt: 0 };

function fmtDuration(ms) {
    var sec = Math.max(1, Math.round(ms / 1000));
    if (sec < 60) return sec + ' s';
    var m = Math.floor(sec / 60), r = sec % 60;
    return m + ' min ' + (r < 10 ? '0' : '') + r + ' s';
}

function updateBatchProgress(currentBatchNum, totalBatches, standardName) {
    var progressDiv = document.getElementById('batch-progress');
    var fill = document.getElementById('batch-progress-fill');
    var text = document.getElementById('batch-progress-text');
    if (progressDiv) progressDiv.style.display = 'block';

    var finalizing = !!standardName && standardName.indexOf('Finalizing') === 0;
    var done = finalizing ? totalBatches : Math.max(0, currentBatchNum - 1);
    var pct = (totalBatches > 0) ? Math.min(100, Math.round((done / totalBatches) * 100)) : 0;
    if (fill) fill.style.width = pct + '%';

    var label = 'Analyzing batch ' + currentBatchNum + ' of ' + totalBatches;
    if (standardName) {
        label += ' (' + standardName + ')';
    }
    var detail = pct + '% done';
    if (analysisTiming.start > 0 && !finalizing) {
        var elapsed = Date.now() - analysisTiming.start - analysisTiming.pausedMs;
        detail += done >= 1
            ? ' · about ' + fmtDuration(elapsed / done * (totalBatches - done)) + ' left'
            : ' · estimating time left…';
    }
    if (text) text.textContent = label + ' — ' + detail;
    setStatus(label + ' — ' + detail);

    var loaderTxt = document.getElementById('loader-text');
    if (loaderTxt) {
        loaderTxt.textContent = label + '…';
    }
    var sub = document.querySelector('#loading-overlay .loader-subtext');
    if (sub) sub.textContent = detail;
}

function hideBatchProgress() {
    var progressDiv = document.getElementById('batch-progress');
    if (progressDiv) progressDiv.style.display = 'none';
}

/**
 * Splits an array of paragraph items into safe batches.
 * Preserves paragraph boundaries (never splits within a paragraph).
 * Batches are sized up to maxWordsPerBatch (default 1000) or maxParasPerBatch (default 25).
 * If a single paragraph exceeds maxWordsPerBatch, it forms its own single-paragraph batch.
 * Preserves stable 0-based global paragraph indices.
 */
function computeSafeBatches(paragraphsData, maxWordsPerBatch, maxParasPerBatch) {
    maxWordsPerBatch = maxWordsPerBatch || 1000;
    maxParasPerBatch = maxParasPerBatch || 25;

    if (!paragraphsData || paragraphsData.length === 0) {
        return [];
    }

    var batches = [];
    var currentBatchParas = [];
    var currentBatchWords = 0;

    for (var i = 0; i < paragraphsData.length; i++) {
        var pData = paragraphsData[i];
        var text = pData.cleanText || '';
        var words = text.split(/\s+/).filter(Boolean).length;

        // If current batch is non-empty and adding this paragraph would exceed limits,
        // seal current batch and start a new one.
        if (currentBatchParas.length > 0 &&
            (currentBatchParas.length >= maxParasPerBatch || (currentBatchWords + words > maxWordsPerBatch))) {
            batches.push(currentBatchParas);
            currentBatchParas = [];
            currentBatchWords = 0;
        }

        currentBatchParas.push(pData);
        currentBatchWords += words;

        // If this single paragraph alone equals or exceeds maxWordsPerBatch,
        // seal it as its own isolated batch immediately so subsequent text starts fresh.
        if (words >= maxWordsPerBatch) {
            batches.push(currentBatchParas);
            currentBatchParas = [];
            currentBatchWords = 0;
        }
    }

    if (currentBatchParas.length > 0) {
        batches.push(currentBatchParas);
    }

    var total = batches.length;
    return batches.map(function(batchList, bIdx) {
        return {
            batchIndex: bIdx,
            batchNumber: bIdx + 1,
            totalBatches: total,
            paragraphs: batchList,
            text: batchList.map(function(p) { return p.cleanText; }).join('\n'),
            globalIndices: batchList.map(function(p) { return p.globalIndex; })
        };
    });
}

/**
 * Sends a batch payload to the specified URL with automatic retries and exponential backoff.
 * Retries on 5xx server errors and network/fetch exceptions. Does not retry 4xx errors.
 */
async function sendBatchWithRetry(url, payload, maxRetries, delayMs, signal) {
    maxRetries = (maxRetries !== undefined) ? maxRetries : 2;
    delayMs = delayMs || 1000;

    var attempt = 0;
    while (attempt <= maxRetries) {
        try {
            var response = await fetch(url, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
                signal: signal
            });

            if (response.ok) {
                var json = await response.json();
                return { ok: true, status: response.status, data: json };
            }

            // 4xx errors indicate client/validation errors that will not succeed upon retry
            if (response.status >= 400 && response.status < 500) {
                var errTxt = await response.text();
                return { ok: false, status: response.status, error: errTxt || response.statusText };
            }

            // 5xx errors: eligible for retry
            if (attempt === maxRetries) {
                var serverErr = await response.text();
                return { ok: false, status: response.status, error: serverErr || response.statusText };
            }
        } catch (err) {
            if (signal && signal.aborted) return { ok: false, aborted: true, error: 'Stopped' };
            // Network failure or fetch exception: eligible for retry
            if (attempt === maxRetries) {
                return { ok: false, error: err.message || String(err) };
            }
        }

        attempt++;
        if (signal && signal.aborted) return { ok: false, aborted: true, error: 'Stopped' };
        await new Promise(function(resolve) { setTimeout(resolve, delayMs); });
        delayMs *= 2; // Exponential backoff
    }

    return { ok: false, error: 'Maximum retries exceeded' };
}

// ── Document Cache & Timeout Guard ───────────────────────
var cachedDocument = {
    fingerprint: null,
    paragraphsData: null,
    fullDocText: null,
    timestamp: 0
};

/**
 * Wraps a promise in a timeout to guarantee the UI never hangs indefinitely.
 */
function withTimeout(promise, ms, timeoutMsg) {
    var timer;
    var timeoutPromise = new Promise(function(_, reject) {
        timer = setTimeout(function() {
            reject(new Error(timeoutMsg || 'Operation timed out after ' + (ms / 1000) + 's'));
        }, ms);
    });
    return Promise.race([
        promise.then(function(res) {
            clearTimeout(timer);
            return res;
        }),
        timeoutPromise
    ]);
}

// ── Analyze Entire Document ──────────────────────────────
async function analyzeEntireDocument() {
    await startWileyTracking();
    showLoader('Reading complete document…');
    setStatus('Reading complete document…');

    var paragraphsData = [];
    var allCleanTexts = [];
    var totalParasInWord = 0;

    // Phase 1: Fast document reading inside isolated Word.run (< 100ms)
    try {
        await Word.run(async function(context) {
            var bodyParagraphs = context.document.body.paragraphs;
            bodyParagraphs.load('text,style');
            await context.sync();

            totalParasInWord = (bodyParagraphs.items && bodyParagraphs.items.length) || 0;
            for (var i = 0; i < totalParasInWord; i++) {
                var rawText = (bodyParagraphs.items[i].text || '').replace(/\r/g, '').replace(/\n/g, '');
                if (rawText.trim().length > 0) {
                    paragraphsData.push({
                        rawText: rawText,
                        cleanText: rawText,
                        globalIndex: i,
                        isHeading: isHeadingStyle(bodyParagraphs.items[i].style)
                    });
                    allCleanTexts.push(rawText);
                }
            }
        });
    } catch (readError) {
        console.error('Error reading document from Word:', readError);
        hideLoader();
        hideBatchProgress();
        setStatus('❌ Could not read document: ' + (readError.message || readError.toString()));
        return;
    }

    if (totalParasInWord === 0 || paragraphsData.length === 0) {
        hideLoader();
        hideBatchProgress();
        setStatus('Document has no readable text content.');
        return;
    }

    // Phase 2: Compute batches & transition UI immediately
    var fullDocText = allCleanTexts.join('\n');
    var currentDocFingerprint = computeDocFingerprint(fullDocText);
    if (lastValidatedDocHash && currentDocFingerprint !== lastValidatedDocHash) {
        docValidationStatus = 'stale';
    }
    lastValidatedDocHash = currentDocFingerprint;
    lastValidatedDocLength = fullDocText.length;

    cachedDocument = {
        fingerprint: currentDocFingerprint,
        paragraphsData: paragraphsData,
        fullDocText: fullDocText,
        timestamp: Date.now()
    };

    currentAnalysisScope = 'full_document';
    docValidationStatus = 'pending';

    var configName = currentProfile.endsWith('.json') ? currentProfile : currentProfile + '.json';
    var standardName = getStandardDisplayName(currentProfile);
    var sessionId = getOrCreateSessionId();

    var batches = computeSafeBatches(paragraphsData, 1000, 25);
    var failedBatches = [];
    var lastBatchError = '';
    var stoppedEarly = null;
    analysisCtl.paused = false; analysisCtl.stopped = false; analysisCtl.abort = new AbortController(); setPauseButton();
    analysisTiming = { start: Date.now(), pausedMs: 0, pauseAt: 0 };
    var verifiedBatchIssues = [];
    var seenVerifiedKeys = new Set();

    showLoader('Analyzing batches (' + standardName + ')…');
    setStatus('Analyzing batch 1 of ' + batches.length + ' (' + standardName + ')…');
    updateBatchProgress(1, batches.length, standardName);

    try {
        for (var bIdx = 0; bIdx < batches.length; bIdx++) {
            var b = batches[bIdx];

            if (!analysisCtl.stopped && analysisCtl.paused) {
                setStatus('⏸ Paused before batch ' + b.batchNumber + ' of ' + batches.length + '. Click Resume or Stop.');
                var lt = document.getElementById('loader-text');
                if (lt) lt.textContent = 'Paused before batch ' + b.batchNumber + ' of ' + batches.length;
                await waitWhilePaused();
            }
            if (analysisCtl.stopped) { stoppedEarly = bIdx; break; }

            if (bIdx > 0 && typeof window.checkMidRunDocFingerprint === 'function') {
                var midRunFp = window.checkMidRunDocFingerprint();
                if (midRunFp && midRunFp !== currentDocFingerprint) {
                    docValidationStatus = 'stale';
                    setStatus('⚠️ Document was modified during analysis. Results invalidated; please re-run analysis.');
                    return;
                }
            }

            updateBatchProgress(b.batchNumber, batches.length, standardName);
            setStatus('Analyzing batch ' + b.batchNumber + ' of ' + batches.length + ' (' + standardName + ')…');

            var batchPayload = {
                text: b.text,
                target_language: currentLanguage,
                config: configName,
                gemini_api_key: geminiApiKey || '',
                is_batch: true,
                batch_index: b.batchIndex,
                total_batches: batches.length,
                session_id: sessionId,
                global_indices: b.globalIndices,
                headings: isWiley() ? headingTexts(paragraphsData.filter(function(p) {
                    return b.globalIndices.indexOf(p.globalIndex) !== -1;
                })) : undefined,
                doc_fingerprint: currentDocFingerprint,
                full_text: fullDocText
            };

            var batchRes = await sendBatchWithRetry(API_BASE + '/analyze', batchPayload, 4, 2000, analysisCtl.abort.signal);
            if (batchRes.aborted || analysisCtl.stopped) { stoppedEarly = bIdx; break; }
            if (!batchRes.ok) {
                failedBatches.push(b.batchNumber);
                lastBatchError = (batchRes.status ? 'HTTP ' + batchRes.status + ': ' : '') + String(batchRes.error || '').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').slice(0, 220);
                console.error('Batch ' + b.batchNumber + ' failed', batchRes);
                continue;
            }

            var batchIssues = batchRes.data || [];
            batchIssues.forEach(function(issue) {
                var uid = getIssueUid(issue);
                var isDocLevel = !!issue.is_document_level || (issue.para_index !== undefined && issue.para_index < 0);

                if (isDocLevel) {
                    issue.is_document_level = true;
                    issue.global_para_index = -1;
                    if (dismissedDocRules.has(issue.rule_id) || dismissedIssueIds.has(uid)) return;
                    var docKey = (issue.rule_id || '') + '::' + (issue.original || '') + '::' + (issue.message || '');
                    if (seenVerifiedKeys.has(docKey)) return;
                    seenVerifiedKeys.add(docKey);
                    verifiedBatchIssues.push(issue);
                    return;
                }

                if (dismissedIssueIds.has(uid)) return;

                var localIdx = issue.para_index;
                var gIdx = issue.global_para_index;
                if (gIdx === undefined || gIdx === null) {
                    gIdx = (b.globalIndices && localIdx !== undefined && localIdx >= 0 && localIdx < b.globalIndices.length)
                        ? b.globalIndices[localIdx]
                        : localIdx;
                }

                if (gIdx >= 0 && gIdx < totalParasInWord) {
                    var targetPara = paragraphsData.find(function(p) { return p.globalIndex === gIdx; });
                    var rawPText = targetPara ? targetPara.rawText : '';
                    var exists = false;
                    if (!issue.original || issue.original.trim() === '') {
                        exists = true;
                    } else if (issue.rule_id === 'AUTHOR_QUERY' || issue.rule_id === 'LANG_GEMINI_AI') {
                        exists = rawPText.trim().length > 0;
                    } else {
                        exists = rawPText.includes(issue.original) ||
                                 normalizeDocText(rawPText).includes(normalizeDocText(issue.original));
                    }

                    if (exists) {
                        issue.global_para_index = gIdx;
                        var charOffset = (issue.char_start !== undefined && issue.char_start >= 0) ? issue.char_start : 0;
                        var paraKey = (issue.rule_id || '') + '::' + gIdx + '::' + (issue.original || '') + '::' + charOffset;
                        if (seenVerifiedKeys.has(paraKey)) return;
                        seenVerifiedKeys.add(paraKey);
                        verifiedBatchIssues.push(issue);
                    }
                }
            });
        }

        if (failedBatches.length === batches.length) {
            setStatus('❌ Analysis failed: could not process document batches.' + (lastBatchError ? ' Reason: ' + lastBatchError : ''));
            return;
        }

        // Run document-wide validation and citation resolution via /finalize-document
        if (stoppedEarly === null) {
            updateBatchProgress(batches.length, batches.length, 'Finalizing document checks…');
            setStatus('Running document-wide checks (' + standardName + ')…');
        }

        var finRes = stoppedEarly !== null ? { ok: false } : await sendBatchWithRetry(API_BASE + '/finalize-document', {
            session_id: sessionId,
            config: configName,
            doc_fingerprint: currentDocFingerprint,
            // Wiley checks across the whole document need every paragraph in order.
            paragraphs: isWiley() ? wileyParagraphList(paragraphsData, totalParasInWord) : undefined
        }, 2, 1000);

        var allIncomingIssues = verifiedBatchIssues.slice();
        if (finRes.ok && finRes.data) {
            var finData = finRes.data;
            var finIssues = finData.issues || [];
            finIssues.forEach(function(iss) {
                var isDocLvl = !!iss.is_document_level || (iss.para_index !== undefined && iss.para_index < 0);
                if (isDocLvl) {
                    iss.is_document_level = true;
                    iss.global_para_index = -1;
                }
                allIncomingIssues.push(iss);
            });
            docValidationStatus = 'validated';
        }
        if (stoppedEarly !== null) docValidationStatus = 'stale';

        allIncomingIssues = await dropObjectSpacing(allIncomingIssues);
        canonicalIssueStore.reconcileFullDocument(allIncomingIssues);
        syncIssuesFromStore();

        var btnAcceptAll = document.getElementById('btn-accept-all');
        if (currentIssues.length > 0) {
            if (btnAcceptAll) btnAcceptAll.disabled = false;
            try {
                await Word.run(async function(hlContext) {
                    var hlParas = hlContext.document.body.paragraphs;
                    await highlightIssues(hlContext, currentIssues, hlParas);
                });
            } catch (e) {
                console.warn('Highlighting encountered error:', e);
            }
            if (failedBatches.length > 0) {
                setStatus('⚠️ Analysis completed with ' + currentIssues.length + ' findings. Batch(es) ' + failedBatches.join(', ') + ' failed to process' + (lastBatchError ? ' (' + lastBatchError + ')' : '') + '. Run Analyze Document again to cover them.');
            } else {
                setStatus('✅ Full-document analysis complete (' + standardName + '). ' + currentIssues.length + ' issue(s) found.');
            }
        } else {
            if (failedBatches.length > 0) {
                setStatus('⚠️ Analysis finished with no findings, but batch(es) ' + failedBatches.join(', ') + ' failed' + (lastBatchError ? ' (' + lastBatchError + ')' : '') + '.');
            } else {
                setStatus('✅ No issues found — Entire document is clean (' + standardName + ')!');
            }
        }
        if (stoppedEarly !== null) {
            setStatus('⏹ Stopped after ' + stoppedEarly + ' of ' + batches.length + ' batches. ' + currentIssues.length +
                ' finding(s) kept; document-wide checks were skipped. Run Analyze Document again for a full check.');
        }
    } catch (analysisError) {
        console.error('analyzeEntireDocument processing error:', analysisError);
        var msg = analysisError ? (analysisError.message || analysisError.toString()) : 'Unknown error';
        setStatus('❌ Analysis failed: ' + msg);
    } finally {
        hideLoader();
        hideBatchProgress();
    }
}

// ── Analyze Selection ────────────────────────────────────
async function analyzeSelection() {
    await startWileyTracking();
    showLoader('Reading selected text…');
    setStatus('Reading selected text…');

    var selectedParasData = [];
    try {
        await Word.run(async function(context) {
            var selection = context.document.getSelection();
            var selParagraphs = selection.paragraphs;
            selParagraphs.load('text,style');

            var bodyParagraphs = null;
            if (!cachedDocument || !cachedDocument.paragraphsData || cachedDocument.paragraphsData.length === 0) {
                bodyParagraphs = context.document.body.paragraphs;
                bodyParagraphs.load('text');
            }
            await context.sync();

            if (bodyParagraphs && bodyParagraphs.items) {
                var pData = [];
                var allClean = [];
                for (var b = 0; b < bodyParagraphs.items.length; b++) {
                    var bText = (bodyParagraphs.items[b].text || '').replace(/\r/g, '').replace(/\n/g, '');
                    if (bText.trim().length > 0) {
                        pData.push({ rawText: bText, cleanText: bText, globalIndex: b });
                        allClean.push(bText);
                    }
                }
                var fullTxt = allClean.join('\n');
                cachedDocument = {
                    fingerprint: computeDocFingerprint(fullTxt),
                    paragraphsData: pData,
                    fullDocText: fullTxt,
                    timestamp: Date.now()
                };
            }

            if (!selParagraphs.items || selParagraphs.items.length === 0) return;

            for (var i = 0; i < selParagraphs.items.length; i++) {
                var rawText = (selParagraphs.items[i].text || '').replace(/\r/g, '').replace(/\n/g, '');
                if (rawText.trim().length > 0) {
                    var gIdx = i;
                    if (cachedDocument && cachedDocument.paragraphsData) {
                        var normRaw = normalizeText(rawText);
                        var match = cachedDocument.paragraphsData.find(function(p) {
                            return normalizeText(p.cleanText) === normRaw;
                        });
                        if (match) gIdx = match.globalIndex;
                    }
                    selectedParasData.push({
                        rawText: rawText,
                        cleanText: rawText,
                        globalIndex: gIdx,
                        isHeading: isHeadingStyle(selParagraphs.items[i].style),
                        localIndex: i
                    });
                }
            }
        });
    } catch (readError) {
        console.error('Error reading selection from Word:', readError);
        hideLoader();
        setStatus('❌ Could not read selection: ' + (readError.message || readError.toString()));
        return;
    }

    if (selectedParasData.length === 0) {
        hideLoader();
        setStatus('Please select text in the document to analyze selection.');
        return;
    }

    var selText = selectedParasData.map(function(p) { return p.cleanText; }).join('\n');
    var fullDocText = cachedDocument ? (cachedDocument.fullDocText || '') : '';
    var currentDocFingerprint = computeDocFingerprint(fullDocText || selText);

    currentAnalysisScope = 'selection';
    docValidationStatus = 'pending';

    var configName = currentProfile.endsWith('.json') ? currentProfile : currentProfile + '.json';
    var standardName = getStandardDisplayName(currentProfile);
    var sessionId = getOrCreateSessionId();

    showLoader('Analyzing selection (' + standardName + ')…');
    setStatus('Analyzing selection (' + standardName + ')…');

    try {
        var selPayload = {
            text: selText,
            target_language: currentLanguage,
            config: configName,
            gemini_api_key: geminiApiKey || '',
            is_selection: true,
            analysis_scope: 'selection',
            full_text: fullDocText,
            session_id: sessionId,
            global_indices: selectedParasData.map(function(p) { return p.globalIndex; }),
            headings: isWiley() ? headingTexts(selectedParasData) : undefined,
            doc_fingerprint: currentDocFingerprint
        };

        var res = await sendBatchWithRetry(API_BASE + '/analyze', selPayload, 2, 1000);
        if (!res.ok) {
            setStatus('❌ Selection analysis failed: ' + (res.error || 'Server error'));
            return;
        }

        var verifiedSelectionIssues = [];
        var seenVerifiedKeys = new Set();
        var rawIssues = res.data || [];

        rawIssues.forEach(function(issue) {
            var uid = getIssueUid(issue);
            var isDocLevel = !!issue.is_document_level || (issue.para_index !== undefined && issue.para_index < 0);

            if (isDocLevel) {
                issue.is_document_level = true;
                issue.global_para_index = -1;
                if (dismissedDocRules.has(issue.rule_id) || dismissedIssueIds.has(uid)) return;
                var docKey = (issue.rule_id || '') + '::' + (issue.original || '') + '::' + (issue.message || '');
                if (seenVerifiedKeys.has(docKey)) return;
                seenVerifiedKeys.add(docKey);
                verifiedSelectionIssues.push(issue);
                return;
            }

            if (dismissedIssueIds.has(uid)) return;

            var localIdx = issue.para_index;
            var gIdx = issue.global_para_index;
            if (gIdx === undefined || gIdx === null) {
                gIdx = (selectedParasData[localIdx] ? selectedParasData[localIdx].globalIndex : localIdx);
            }
            issue.global_para_index = gIdx;

            var charOffset = (issue.char_start !== undefined && issue.char_start >= 0) ? issue.char_start : 0;
            var paraKey = (issue.rule_id || '') + '::' + gIdx + '::' + (issue.original || '') + '::' + charOffset;
            if (seenVerifiedKeys.has(paraKey)) return;
            seenVerifiedKeys.add(paraKey);
            verifiedSelectionIssues.push(issue);
        });

        var rawParas = selectedParasData.map(function(p) { return p.cleanText; });
        var analyzedIndices = selectedParasData.map(function(p) { return p.globalIndex; });
        verifiedSelectionIssues = await dropObjectSpacing(verifiedSelectionIssues);
        canonicalIssueStore.addOrUpdateSelection(verifiedSelectionIssues, analyzedIndices, rawParas);
        syncIssuesFromStore();

        var btnAcceptAll = document.getElementById('btn-accept-all');
        if (currentIssues.length > 0) {
            if (btnAcceptAll) btnAcceptAll.disabled = false;
            try {
                await Word.run(async function(hlContext) {
                    var sel = hlContext.document.getSelection();
                    await highlightIssues(hlContext, currentIssues, sel.paragraphs);
                });
            } catch (e) {
                console.warn('Highlighting selection error:', e);
            }
        }
        setStatus('✅ Selection analysis complete (' + standardName + '). ' + verifiedSelectionIssues.length + ' finding(s) in selection.');
    } catch (selError) {
        console.error('analyzeSelection processing error:', selError);
        var msg = selError ? (selError.message || selError.toString()) : 'Unknown error';
        setStatus('❌ Analysis failed: ' + msg);
    } finally {
        hideLoader();
        hideBatchProgress();
    }
}

// Backwards-compatible alias
var analyzeDocument = analyzeEntireDocument;

// ── Summary Bar ──────────────────────────────────────────
// ── Category Counts & Summary Bar (Single Source of Truth) ─
function updateCategoryCounts() {
    var counts = canonicalIssueStore.getCounts(selectedStatus);
    var catMap = {
        'count-all': counts.categories.all,
        'count-spelling': counts.categories.spelling,
        'count-grammar': counts.categories.grammar,
        'count-punctuation': counts.categories.punctuation,
        'count-style': counts.categories.style,
        'count-formatting': counts.categories.formatting,
        'count-references': counts.categories.references,
        'count-other': counts.categories.other,
        // Legacy aliases:
        'count-numbers': counts.categories.other,
        'count-symbols': counts.categories.other,
        'count-structure': counts.categories.formatting,
        'count-wording': counts.categories.style
    };
    for (var id in catMap) {
        var el = document.getElementById(id);
        if (el) {
            el.textContent = '(' + (catMap[id] !== undefined ? catMap[id] : 0) + ')';
        }
    }

    var statusMap = {
        'status-count-active': counts.totalActive,
        'status-count-pending': counts.pending,
        'status-count-review': counts.needsReview,
        'status-count-resolved': counts.resolved,
        'status-count-dismissed': counts.dismissed,
        'status-count-all': counts.totalAll
    };
    for (var sid in statusMap) {
        var sel = document.getElementById(sid);
        if (sel) {
            sel.textContent = statusMap[sid] !== undefined ? statusMap[sid] : 0;
        }
    }
}

function updateSummaryBar() {
    var bar = document.getElementById('summary-bar');
    if (!bar) return;

    var counts = canonicalIssueStore.getCounts();

    var elTotal = document.getElementById('sum-total');
    var elErrors = document.getElementById('sum-errors');
    var elWarnings = document.getElementById('sum-warnings');
    var elPending = document.getElementById('sum-pending');
    var elConfirmed = document.getElementById('sum-confirmed-missing');
    var elReview = document.getElementById('sum-review');
    var elResolved = document.getElementById('sum-resolved');
    var elDismissed = document.getElementById('sum-dismissed');

    if (elTotal) elTotal.textContent = counts.totalActive + (counts.totalActive === 1 ? ' issue' : ' issues');
    if (elErrors) elErrors.textContent = counts.errors + (counts.errors === 1 ? ' error' : ' errors');
    if (elWarnings) elWarnings.textContent = counts.warnings + (counts.warnings === 1 ? ' warning' : ' warnings');

    if (elPending) {
        elPending.textContent = counts.pending + ' pending validation';
        elPending.style.display = counts.pending > 0 ? 'flex' : 'none';
    }
    if (elConfirmed) {
        elConfirmed.textContent = counts.confirmedMissing + ' missing refs';
        elConfirmed.style.display = counts.confirmedMissing > 0 ? 'flex' : 'none';
    }
    if (elReview) {
        elReview.textContent = counts.needsReview + ' needs review';
        elReview.style.display = counts.needsReview > 0 ? 'flex' : 'none';
    }
    if (elResolved) {
        elResolved.textContent = counts.resolved + ' resolved';
        elResolved.style.display = counts.resolved > 0 ? 'flex' : 'none';
    }
    if (elDismissed) {
        elDismissed.textContent = counts.dismissed + ' dismissed';
        elDismissed.style.display = counts.dismissed > 0 ? 'flex' : 'none';
    }

    var hasAny = (counts.totalActive > 0 || counts.pending > 0 || counts.confirmedMissing > 0 || counts.resolved > 0 || counts.dismissed > 0);
    bar.style.display = hasAny ? 'flex' : 'none';
}

function syncIssuesFromStore() {
    // "Citation verified" is not something to fix, so Wiley editors are not shown it.
    if (isWiley()) {
        canonicalIssueStore.issues.forEach(function(issue, key) {
            if (issue.rule_id === 'REF_CITATION_RESOLVED') canonicalIssueStore.issues.delete(key);
        });
    }
    currentIssues = canonicalIssueStore.getAllIssues();
    window.currentIssues = currentIssues;
    updateCategoryCounts();
    updateSummaryBar();
    renderIssues();
    var btnAcceptAll = document.getElementById('btn-accept-all');
    if (btnAcceptAll) {
        var fixableCount = currentIssues.filter(function(i) {
            return (i.status !== 'resolved' && i.status !== 'dismissed' && i.corrected);
        }).length;
        btnAcceptAll.disabled = (fixableCount === 0);
    }
}

// ── Highlight ────────────────────────────────────────────
async function highlightIssues(context, issues, targetParagraphs) {
    if (!issues || issues.length === 0 || !targetParagraphs || isWiley()) return;
    try {
        targetParagraphs.load('items');
        await context.sync();

        var maxHighlights = Math.min(issues.length, 30);
        for (var i = 0; i < maxHighlights; i++) {
            var issue = issues[i];
            if (!issue.original || issue.original.trim() === '') continue;

            var idx = issue.global_para_index !== undefined ? issue.global_para_index : issue.para_index;
            if (idx === undefined || idx < 0 || !targetParagraphs.items || idx >= targetParagraphs.items.length) continue;

            try {
                var para = targetParagraphs.items[idx];
                if (issue.original.length > 250) {
                    para.font.highlightColor = 'Yellow';
                } else {
                    var sr = para.search(issue.original, { matchCase: true });
                    sr.load('items');
                    await context.sync();
                    if (sr.items) {
                        for (var j = 0; j < sr.items.length; j++) {
                            sr.items[j].font.highlightColor = 'Yellow';
                        }
                    }
                }
            } catch(e) { /* skip unhighlightable paragraphs */ }
        }
        await context.sync();
    } catch(e) {
        console.warn('highlightIssues error:', e);
    }
}

function clearIssueHighlight(issue) {
    if (!issue || isWiley()) return;
    var idx = issue.global_para_index !== undefined ? issue.global_para_index : issue.para_index;
    if (idx === undefined || idx < 0) return;
    try {
        Word.run(async function(context) {
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('items');
            await context.sync();
            if (!paragraphs.items || idx >= paragraphs.items.length) return;
            var para = paragraphs.items[idx];
            if (issue.original && issue.original.length > 250) {
                para.font.highlightColor = null;
            } else if (issue.original) {
                var sr = para.search(issue.original, { matchCase: true });
                sr.load('items');
                await context.sync();
                if (sr.items && sr.items.length > 0) {
                    for (var j = 0; j < sr.items.length; j++) sr.items[j].font.highlightColor = null;
                } else {
                    para.font.highlightColor = null;
                }
            }
            await context.sync();
        }).catch(function(e) { console.warn('Clear highlight error:', e); });
    } catch(e) {}
}

function resolveIssueByKey(key) {
    var issue = canonicalIssueStore.getIssue(key);
    if (!issue) return;
    canonicalIssueStore.setIssueStatus(key, 'resolved', { resolved_by: 'user_manual' });
    clearIssueHighlight(issue);
    logAudit(issue, 'RESOLVED', '');
    syncIssuesFromStore();
}

function dismissIssueByKey(key) {
    var issue = canonicalIssueStore.getIssue(key);
    if (!issue) return;
    canonicalIssueStore.setIssueStatus(key, 'dismissed', { resolved_by: 'user_dismissed' });
    dismissedIssueIds.add(getIssueUid(issue));
    if (issue.is_document_level || (issue.para_index !== undefined && issue.para_index < 0)) {
        dismissedDocRules.add(issue.rule_id);
    }
    clearIssueHighlight(issue);
    logAudit(issue, 'DISMISSED', '');
    syncIssuesFromStore();
}

function reopenIssueByKey(key) {
    var issue = canonicalIssueStore.getIssue(key);
    if (!issue) return;
    canonicalIssueStore.setIssueStatus(key, 'active');
    syncIssuesFromStore();
}

function resolveIssue(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    var key = issue.canonicalKey || canonicalIssueStore.getIssueKey(issue);
    resolveIssueByKey(key);
}

function dismissIssue(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    var key = issue.canonicalKey || canonicalIssueStore.getIssueKey(issue);
    dismissIssueByKey(key);
}

function reopenIssue(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    var key = issue.canonicalKey || canonicalIssueStore.getIssueKey(issue);
    reopenIssueByKey(key);
}

// ── Create Issue Card ────────────────────────────────────
function createIssueCard(issue, index, isDocLevel) {
    var card = document.createElement('div');
    card.id = 'issue-' + index;
    var key = issue.canonicalKey || canonicalIssueStore.getIssueKey(issue);
    card.setAttribute('data-key', key);

    var status = issue.status || (issue.dismissed ? 'dismissed' : (issue.resolved ? 'resolved' : 'active'));
    var isPending = (status === 'pending_validation' || isPendingValidationIssue(issue));
    var isNeedsReview = (status === 'needs_review' || isNeedsReviewIssue(issue));
    var isConfirmedMissing = (status === 'confirmed_missing' || issue.rule_id === 'REF_CITATION_MISSING');
    var isResolved = (status === 'resolved');
    var isDismissed = (status === 'dismissed');
    var isAuthorQuery = (issue.rule_id === 'AUTHOR_QUERY');

    var sev = (issue.severity || 'warning').toLowerCase();
    var cardClass = 'issue-card';

    if (isResolved) {
        cardClass += ' status-resolved';
    } else if (isDismissed) {
        cardClass += ' status-dismissed';
    } else if (isPending) {
        cardClass += ' severity-pending-val';
    } else if (isConfirmedMissing || sev === 'error') {
        cardClass += ' severity-error';
    } else if (isAuthorQuery) {
        cardClass += ' severity-query';
    } else {
        cardClass += ' severity-warning';
    }

    if (isDocLevel) cardClass += ' doc-level-card';
    if (issue.is_stale) cardClass += ' issue-card-stale';

    card.className = cardClass;

    // Status Badges
    var statusBadgeHtml = '';
    if (isResolved) {
        var resLabel = (issue.resolved_by === 'reference_matched') ? 'Ref Matched' : 'Resolved';
        statusBadgeHtml = '<span class="badge badge-status-resolved">' + escHtml(resLabel) + '</span>';
    } else if (isDismissed) {
        statusBadgeHtml = '<span class="badge badge-status-dismissed">Dismissed</span>';
    } else if (isConfirmedMissing) {
        statusBadgeHtml = '<span class="badge badge-status-missing">Missing Ref</span>';
    } else if (isPending) {
        statusBadgeHtml = '<span class="badge badge-pending">Pending Validation</span>';
    } else if (isNeedsReview) {
        statusBadgeHtml = '<span class="badge badge-needs-review">Needs Review</span>';
    } else if (isAuthorQuery) {
        statusBadgeHtml = '<span class="badge badge-aq">AQ</span>';
    } else {
        var sevBadgeClass = (sev === 'error') ? 'badge-error' : 'badge-warning';
        statusBadgeHtml = '<span class="badge ' + sevBadgeClass + '">' + escHtml(issue.severity || 'Warn') + '</span>';
    }

    var staleBadge = issue.is_stale ? '<span class="badge badge-stale" style="background:#fff3cd;color:#856404;font-size:0.7rem;padding:2px 5px;border-radius:3px;">Stale</span>' : '';
    var staleBanner = issue.is_stale ? '<div class="stale-banner" style="font-size:0.75rem;color:#856404;background:#fff3cd;padding:4px 6px;border-radius:4px;margin-bottom:6px;">⚠️ Document was modified. Re-analysis required.</div>' : '';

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

    // Action Buttons
    var actionsHtml = '';
    if (isResolved || isDismissed) {
        actionsHtml = '<button class="btn-action reopen" data-action="reopen" data-key="' + escAttr(key) + '">↩ Reopen</button>';
    } else {
        if (issue.corrected) {
            actionsHtml += '<button class="btn-action accept" data-action="accept" data-key="' + escAttr(key) + '" data-index="' + index + '">✔ Accept</button>';
        }
        if (issue.original && !isDocLevel) {
            actionsHtml += '<button class="btn-action edit" data-action="edit" data-key="' + escAttr(key) + '" data-index="' + index + '">✎ Edit</button>';
        }
        if (isWiley() && !isDocLevel && isAuthorQueryRule(issue)) {
            actionsHtml += '<button class="btn-action edit" data-action="comment" data-key="' + escAttr(key) + '">💬 Add comment</button>';
        }
        actionsHtml += '<button class="btn-action resolve" data-action="resolve" data-key="' + escAttr(key) + '" data-index="' + index + '">✔ Resolve</button>';
        actionsHtml += '<button class="btn-action dismiss" data-action="dismiss" data-key="' + escAttr(key) + '" data-index="' + index + '">✕ Dismiss</button>';
    }

    card.innerHTML =
        '<div class="issue-header">' +
            '<span class="issue-rule">' + escHtml(issue.rule_id) + '</span>' +
            '<div class="issue-badges">' +
                '<span class="badge badge-category">' + escHtml(issue.category || 'General') + '</span>' +
                (isDocLevel ? '<span class="badge badge-doc-level">Doc-wide</span>' : '') +
                statusBadgeHtml +
                staleBadge +
            '</div>' +
        '</div>' +
        staleBanner +
        '<div class="issue-msg">' + escHtml(issue.message || '') + '</div>' +
        (isDocLevel ? '<div class="doc-level-note">📄 Document-level finding (applies across the manuscript)</div>' : '') +
        previewBoxHtml +
        '<div class="card-actions">' + actionsHtml + '</div>';

    card.addEventListener('click', function(e) {
        var t = e.target;
        if (t.tagName === 'BUTTON' || t.tagName === 'INPUT' || (t.closest && t.closest('button'))) return;
        navigateToIssue(index);
    });

    var btns = card.querySelectorAll('[data-action]');
    btns.forEach(function(btn) {
        btn.addEventListener('click', function(e) {
            e.stopPropagation();
            var action = btn.getAttribute('data-action');
            var k = btn.getAttribute('data-key');
            var idx = parseInt(btn.getAttribute('data-index'), 10);
            if (action === 'accept') applyFixByKey(k, idx);
            if (action === 'edit') editFix(idx);
            if (action === 'comment') addQueryComment(k);
            if (action === 'resolve') resolveIssueByKey(k);
            if (action === 'dismiss' || action === 'ignore') dismissIssueByKey(k);
            if (action === 'reopen') reopenIssueByKey(k);
        });
    });

    return card;
}

// ── Render Issues ────────────────────────────────────────
function renderIssues() {
    // Rebuilding the list resets its scroll position; keep the reader where they were.
    var holder = document.getElementById('issues-container');
    var scrollers = [];
    for (var el = holder; el; el = el.parentElement) {
        if (el.scrollTop > 0) scrollers.push([el, el.scrollTop]);
    }
    try { renderIssuesInner(); } finally {
        scrollers.forEach(function (p) { p[0].scrollTop = p[1]; });
    }
}

function renderIssuesInner() {
    var container = document.getElementById('issues-container');
    if (!container) return;
    container.innerHTML = '';

    var manualCount = 0;
    var docLevelItems = [];
    var paraLevelItems = [];
    var pendingValidationItems = [];

    var allIssues = canonicalIssueStore.getAllIssues();
    var activeIssues = [];

    allIssues.forEach(function(issue, index) {
        var status = getIssueStatus(issue);
        var isResolved = (status === 'resolved');
        var isDismissed = (status === 'dismissed');
        if (!isResolved && !isDismissed) {
            activeIssues.push(issue);
        }

        // 1. Status Filter Check
        var matchesStatus = false;
        if (selectedStatus === 'all') {
            matchesStatus = true;
        } else if (selectedStatus === 'active') {
            matchesStatus = (!isResolved && !isDismissed);
        } else {
            matchesStatus = (status === selectedStatus);
        }
        if (!matchesStatus) return;

        // 2. Category Filter Check
        var catKey = getIssueCategoryKey(issue);
        var matchesCategory = (selectedCategory === 'all' || catKey === selectedCategory);
        if (!matchesCategory) return;

        // 3. Search Keyword Check
        if (searchKeyword) {
            var orig = (issue.original || '').toLowerCase();
            var corr = (issue.corrected || '').toLowerCase();
            var msg = (issue.message || '').toLowerCase();
            var rule = (issue.rule_id || '').toLowerCase();
            var cat = (issue.category || '').toLowerCase();
            if (!orig.includes(searchKeyword) &&
                !corr.includes(searchKeyword) &&
                !msg.includes(searchKeyword) &&
                !rule.includes(searchKeyword) &&
                !cat.includes(searchKeyword)) {
                return;
            }
        }

        var isPending = (status === 'pending_validation' || isPendingValidationIssue(issue));
        var isDocLevel = !!issue.is_document_level || (issue.para_index !== undefined && issue.para_index < 0);

        if (isPending) {
            pendingValidationItems.push({ issue: issue, index: index });
        } else if (isDocLevel) {
            docLevelItems.push({ issue: issue, index: index });
        } else {
            if (!issue.corrected && !isResolved && !isDismissed) manualCount++;
            paraLevelItems.push({ issue: issue, index: index });
        }
    });

    var visibleCount = docLevelItems.length + paraLevelItems.length + pendingValidationItems.length;

    // 0. Render Stale Invalidation Banner if document was modified after full validation
    if (docValidationStatus === 'stale') {
        var staleBanner = document.createElement('div');
        staleBanner.className = 'stale-validation-banner';
        staleBanner.id = 'stale-validation-banner';
        staleBanner.innerHTML =
            '<strong>⚠️ Document edited:</strong> Previous full-document validation is stale. Re-run analysis on the full document to update reference validation.';
        container.appendChild(staleBanner);
    }

    // 1. Render Document-Level Section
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

    // 2. Render Pending Full-Document Validation Section
    if (pendingValidationItems.length > 0) {
        var pendingSection = document.createElement('div');
        pendingSection.className = 'pending-validation-section';
        pendingSection.id = 'pending-validation-section';
        pendingSection.innerHTML =
            '<div class="section-badge-header pending-header">' +
                '<span class="section-title">⏳ Pending Full-Document Validation</span>' +
                '<span class="section-subtitle">' + pendingValidationItems.length + ' citation' + (pendingValidationItems.length > 1 ? 's' : '') + '</span>' +
            '</div>' +
            '<div class="pending-banner-msg">' +
                'ℹ️ Reference matching requires full-document analysis. References located outside the current selection will be evaluated during full-document analysis.' +
            '</div>';

        pendingValidationItems.forEach(function(item) {
            pendingSection.appendChild(createIssueCard(item.issue, item.index, false));
        });
        container.appendChild(pendingSection);
    } else if (currentAnalysisScope === 'selection' && (selectedCategory === 'all' || selectedCategory === 'references') && selectedStatus === 'active') {
        var infoNotice = document.createElement('div');
        infoNotice.className = 'selection-scope-notice';
        infoNotice.innerHTML = 'ℹ️ Reference matching requires full-document analysis.';
        container.appendChild(infoNotice);
    }

    // 3. Render Paragraph-Level Section
    if (paraLevelItems.length > 0) {
        var paraSection = document.createElement('div');
        paraSection.className = 'para-level-section';
        paraSection.id = 'para-level-section';

        paraLevelItems.forEach(function(item) {
            paraSection.appendChild(createIssueCard(item.issue, item.index, false));
        });
        container.appendChild(paraSection);
    }

    if (visibleCount > 0) {
        var statusMsg = 'Showing ' + visibleCount + ' issue' + (visibleCount === 1 ? '' : 's');
        if (selectedCategory !== 'all') {
            var catDisplayMap = {
                spelling: 'Spelling',
                grammar: 'Grammar',
                punctuation: 'Punctuation',
                style: 'Style',
                formatting: 'Formatting',
                references: 'Citations / References',
                other: 'Other'
            };
            statusMsg += ' in ' + (catDisplayMap[selectedCategory] || selectedCategory);
        }
        if (selectedStatus !== 'active') {
            var statDisplayMap = {
                pending_validation: 'Pending Validation',
                needs_review: 'Review Required',
                resolved: 'Resolved',
                dismissed: 'Dismissed',
                all: 'All'
            };
            statusMsg += ' (' + (statDisplayMap[selectedStatus] || selectedStatus) + ')';
        }
        if (searchKeyword) statusMsg += ' matching "' + searchKeyword + '"';
        if (manualCount > 0) statusMsg += ' • ' + manualCount + ' manual review';
        setStatus(statusMsg);
    }

    if (visibleCount === 0 && allIssues.length > 0) {
        if (searchKeyword) {
            container.innerHTML =
                '<div class="empty-state">' +
                    '<div class="empty-state-icon">🔍</div>' +
                    '<p>No findings matching "<strong>' + escHtml(searchKeyword) + '</strong>".</p>' +
                    '<button class="btn-ghost" style="margin-top:8px;font-size:0.75rem;" onclick="clearSearchFilter()">Clear Search</button>' +
                '</div>';
        } else if (activeIssues.length === 0 && selectedStatus === 'active') {
            container.innerHTML =
                '<div class="empty-state">' +
                    '<div class="empty-state-icon">🎉</div>' +
                    '<p>All issues resolved or dismissed.</p>' +
                '</div>';
        } else {
            var catName = selectedCategory === 'all' ? 'All Categories' : selectedCategory;
            var statName = selectedStatus.replace('_', ' ');
            container.innerHTML =
                '<div class="empty-state">' +
                    '<div class="empty-state-icon">🔍</div>' +
                    '<p>No issues found for <strong>' + escHtml(catName) + '</strong> with status <strong>' + escHtml(statName) + '</strong>.</p>' +
                    '<button class="btn-ghost" style="margin-top:8px;font-size:0.75rem;" onclick="selectCategoryFilter(\'all\'); selectStatusFilter(\'active\');">Show All Active Issues</button>' +
                '</div>';
        }
    } else if (allIssues.length === 0) {
        container.innerHTML =
            '<div class="empty-state" id="initial-empty-state">' +
                '<div class="empty-state-aura">' +
                    '<div class="empty-state-icon">📋</div>' +
                '</div>' +
                '<h3>Ready to Copyedit</h3>' +
                '<p>Open your manuscript in Word, select a style profile, then click <strong>Analyze Document</strong> or select paragraphs to verify.</p>' +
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
        card.scrollIntoView({ behavior: 'auto', block: 'nearest' });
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
            paragraphs.load('text');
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

// Helper to check if a paragraph contains the issue's snippet or context
function paraContainsIssue(pText, issue) {
    if (!pText) return false;
    var cleanNav = (issue.nav_context || '').trim();
    if (cleanNav && cleanNav.length > 3 && pText.includes(cleanNav)) return true;
    var normP = normalizeDocText(pText);
    if (cleanNav && cleanNav.length > 3 && normP.includes(normalizeDocText(cleanNav))) return true;

    var cleanOrig = (issue.original || '').trim();
    if (!cleanOrig) return true;
    if (pText.includes(cleanOrig)) return true;
    var normOrig = normalizeDocText(cleanOrig);
    if (normP.includes(normOrig)) return true;
    if (normP.toLowerCase().includes(normOrig.toLowerCase())) return true;
    return false;
}

// Multi-tiered target paragraph resolver
function findTargetParagraph(paragraphs, issue) {
    if (!paragraphs || !paragraphs.items || paragraphs.items.length === 0) return null;
    var totalParas = paragraphs.items.length;
    var expectedIdx = (issue.global_para_index !== undefined && issue.global_para_index >= 0)
        ? issue.global_para_index
        : (issue.para_index !== undefined && issue.para_index >= 0 ? issue.para_index : -1);

    var cleanOrig = (issue.original || '').trim();

    // 1. Direct index match
    if (expectedIdx >= 0 && expectedIdx < totalParas) {
        var direct = paragraphs.items[expectedIdx];
        if (!cleanOrig || paraContainsIssue(direct.text, issue)) {
            return direct;
        }
    }

    // 2. Nearby window match (+/- 6 paragraphs)
    if (expectedIdx >= 0 && cleanOrig) {
        for (var offset = 1; offset <= 6; offset++) {
            var beforeIdx = expectedIdx - offset;
            if (beforeIdx >= 0 && paraContainsIssue(paragraphs.items[beforeIdx].text, issue)) {
                return paragraphs.items[beforeIdx];
            }
            var afterIdx = expectedIdx + offset;
            if (afterIdx < totalParas && paraContainsIssue(paragraphs.items[afterIdx].text, issue)) {
                return paragraphs.items[afterIdx];
            }
        }
    }

    // 3. Document-wide scan: pick the paragraph containing the snippet closest to expectedIdx
    if (cleanOrig) {
        var bestPara = null;
        var minDistance = 999999;
        for (var i = 0; i < totalParas; i++) {
            if (paraContainsIssue(paragraphs.items[i].text, issue)) {
                var dist = expectedIdx >= 0 ? Math.abs(i - expectedIdx) : i;
                if (dist < minDistance) {
                    minDistance = dist;
                    bestPara = paragraphs.items[i];
                }
            }
        }
        if (bestPara) return bestPara;
    }

    // 4. Fallback to expectedIdx if valid in document
    if (expectedIdx >= 0 && expectedIdx < totalParas) {
        return paragraphs.items[expectedIdx];
    }

    return null;
}

// Helper to find exact range based on char_start index
async function findExactRange(context, para, issue) {
    var orig = (issue.original || '').trim();
    if (!orig) return null;

    var searchQueries = [];
    if (issue.nav_context && issue.nav_context.trim().length > 3 && issue.nav_context.length <= 250) {
        searchQueries.push({ text: issue.nav_context.trim(), isNav: true });
    }
    if (orig.length <= 250) {
        searchQueries.push({ text: orig, isNav: false });
        var curly = orig.replace(/"/g, '“').replace(/'/g, '’');
        if (curly !== orig) searchQueries.push({ text: curly, isNav: false });
        var straight = orig.replace(/[\u201C\u201D]/g, '"').replace(/[\u2018\u2019]/g, "'");
        if (straight !== orig && straight !== curly) searchQueries.push({ text: straight, isNav: false });
        var dashed = orig.replace(/[\u2013\u2014]/g, '-');
        if (dashed !== orig) searchQueries.push({ text: dashed, isNav: false });
    } else {
        searchQueries.push({ text: orig.slice(0, 60), isNav: false });
    }

    for (var qIdx = 0; qIdx < searchQueries.length; qIdx++) {
        var q = searchQueries[qIdx];
        try {
            var sr = para.search(q.text, { matchCase: true });
            sr.load('items');
            await context.sync();
            if (sr.items.length === 0) {
                sr = para.search(q.text, { matchCase: false });
                sr.load('items');
                await context.sync();
            }

            if (sr.items && sr.items.length > 0) {
                if (q.isNav) {
                    if (orig && orig.length <= 250) {
                        for (var itemIdx = 0; itemIdx < sr.items.length; itemIdx++) {
                            var ctxMatch = sr.items[itemIdx];
                            var innerSr = ctxMatch.search(orig, { matchCase: false });
                            innerSr.load('items');
                            await context.sync();
                            if (innerSr.items && innerSr.items.length > 0) {
                                return innerSr.items[0];
                            }
                        }
                    }
                    return sr.items[0];
                } else {
                    if (sr.items.length === 1 || issue.char_start === undefined || issue.char_start < 0) {
                        return sr.items[0];
                    }
                    var paraStart = para.getRange(Word.RangeLocation.start);
                    var prefixRanges = [];
                    for (var m = 0; m < sr.items.length; m++) {
                        var prefix = sr.items[m].expandTo(paraStart);
                        prefix.load('text');
                        sr.items[m].load('text');
                        prefixRanges.push(prefix);
                    }
                    await context.sync();
                    var bestMatch = sr.items[0];
                    var minDiff = 999999;
                    for (var m = 0; m < sr.items.length; m++) {
                        var computedOffset = prefixRanges[m].text.length - sr.items[m].text.length;
                        var diff = Math.abs(computedOffset - issue.char_start);
                        if (diff < minDiff) {
                            minDiff = diff;
                            bestMatch = sr.items[m];
                        }
                    }
                    return bestMatch;
                }
            }
        } catch (searchErr) {
            console.warn('findExactRange search error:', q.text, searchErr);
        }
    }
    return null;
}

// ── Navigate ─────────────────────────────────────────────
async function navigateToIssue(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    highlightActiveCard(index);

    var hasLocation = (issue.global_para_index !== undefined && issue.global_para_index >= 0) ||
                      (issue.para_index !== undefined && issue.para_index >= 0) ||
                      (issue.original && issue.original.trim().length > 0);
    if (!hasLocation) {
        setStatus('📄 Manuscript-wide finding: applies across the entire document.');
        return;
    }

    try {
        await Word.run(async function(context) {
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('text');
            await context.sync();

            var targetPara = findTargetParagraph(paragraphs, issue);

            // If not found in loaded paragraphs, try native body search
            if (!targetPara && issue.original && issue.original.trim().length > 0) {
                var searchPhrase = issue.original.trim();
                if (searchPhrase.length > 250) searchPhrase = searchPhrase.slice(0, 60);
                try {
                    var bodySr = context.document.body.search(searchPhrase, { matchCase: true });
                    bodySr.load('items');
                    await context.sync();
                    if (bodySr.items.length === 0) {
                        bodySr = context.document.body.search(searchPhrase, { matchCase: false });
                        bodySr.load('items');
                        await context.sync();
                    }
                    if (bodySr.items && bodySr.items.length > 0) {
                        bodySr.items[0].select();
                        await context.sync();
                        setStatus('✅ Navigated to finding in document.');
                        return;
                    }
                } catch (bSrErr) {
                    console.warn('Body search error:', bSrErr);
                }
            }

            if (!targetPara) {
                setStatus('⚠️ Finding text could not be located in document.');
                return;
            }

            if (!issue.original || issue.original.length > 250) {
                targetPara.select();
                setStatus('✅ Navigated to paragraph.');
            } else {
                var exactRange = await findExactRange(context, targetPara, issue);
                if (exactRange) {
                    exactRange.select();
                    setStatus('✅ Navigated to exact finding.');
                } else {
                    targetPara.select();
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
async function applyFixByKey(key, index) {
    var issue = canonicalIssueStore.getIssue(key) || (index !== undefined ? currentIssues[index] : null);
    if (!issue || !issue.corrected) return;
    var applied = true;
    try {
        await Word.run(async function(context) {
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('text');
            await context.sync();

            var targetPara = findTargetParagraph(paragraphs, issue);
            if (!targetPara) {
                setStatus('⚠️ Cannot apply fix: target location no longer exists in the document.');
                return;
            }

            targetPara.load('text');
            await context.sync();

            if (isWiley()) {
                enableTrackChanges(context);
                applied = await applyWileyFix(context, targetPara, issue);
            } else if (issue.original && issue.original.length > 250) {
                targetPara.insertText(issue.corrected, Word.InsertLocation.replace);
                targetPara.font.highlightColor = null;
            } else {
                var exactRange = await findExactRange(context, targetPara, issue);
                if (exactRange) {
                    exactRange.insertText(issue.corrected, Word.InsertLocation.replace);
                    exactRange.font.highlightColor = null;
                } else if (issue.original) {
                    var pText = targetPara.text;
                    if (pText.includes(issue.original)) {
                        var newText = pText.replace(issue.original, issue.corrected);
                        targetPara.insertText(newText, Word.InsertLocation.replace);
                    } else {
                        var reg = new RegExp(escapeRegExp(issue.original), 'i');
                        var newText = pText.replace(reg, issue.corrected);
                        targetPara.insertText(newText, Word.InsertLocation.replace);
                    }
                    targetPara.font.highlightColor = null;
                }
            }
            await context.sync();
        });

        if (!applied) {
            setStatus('⚠️ Not applied: the text was not found, or it is inside an equation. Please edit it in Word.');
            return;
        }
        canonicalIssueStore.setIssueStatus(key, 'resolved', { resolved_by: 'fix_applied' });
        if (docValidationStatus === 'validated') {
            docValidationStatus = 'stale';
        }
        logAudit(issue, 'ACCEPTED', issue.corrected);
        syncIssuesFromStore();
    } catch(e) {
        console.error(e);
        setStatus('Error applying fix: ' + (e.message || e));
    }
}

async function applyFix(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    var key = issue.canonicalKey || canonicalIssueStore.getIssueKey(issue);
    await applyFixByKey(key, index);
}

// ── Ignore / Dismiss Fix ─────────────────────────────────
function ignoreFix(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    var key = issue.canonicalKey || canonicalIssueStore.getIssueKey(issue);
    dismissIssueByKey(key);
}

// ── Edit Fix ─────────────────────────────────────────────
function editFix(index) {
    var issue = currentIssues[index];
    if (!issue) return;
    var preview = document.getElementById('preview-' + index);
    if (!preview) return;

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
    var all = canonicalIssueStore.getAllIssues();
    var fixable = [];
    all.forEach(function(iss, i) {
        var status = iss.status || (iss.dismissed ? 'dismissed' : (iss.resolved ? 'resolved' : 'active'));
        if (status !== 'resolved' && status !== 'dismissed' && iss.corrected) {
            fixable.push({ key: iss.canonicalKey || canonicalIssueStore.getIssueKey(iss), issue: iss });
        }
    });

    var manualOnly = all.filter(function(iss) {
        var status = iss.status || (iss.dismissed ? 'dismissed' : (iss.resolved ? 'resolved' : 'active'));
        return status !== 'resolved' && status !== 'dismissed' && !iss.corrected;
    }).length;

    if (fixable.length === 0) {
        setStatus('No auto-fixable issues remaining.');
        return;
    }

    setStatus('Applying ' + fixable.length + ' fix(es)…');
    showLoader('Applying ' + fixable.length + ' fix(es)…');

    try {
        await Word.run(async function(context) {
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('text');
            await context.sync();

            var byPara = {};
            fixable.forEach(function(f) {
                var pidx = f.issue.global_para_index !== undefined ? f.issue.global_para_index : f.issue.para_index;
                if (!byPara[pidx]) byPara[pidx] = [];
                byPara[pidx].push(f);
            });

            var total = fixable.length;
            var applied = 0;
            if (isWiley()) enableTrackChanges(context);

            for (var pidx in byPara) {
                pidx = parseInt(pidx, 10);
                if (pidx < 0 || pidx >= paragraphs.items.length) continue;
                var para = paragraphs.items[pidx];
                var fixes = byPara[pidx];
                para.load('text');
                await context.sync();

                for (var k = 0; k < fixes.length; k++) {
                    var issue = fixes[k].issue;
                    if (issue.original && !para.text.includes(issue.original)) continue;
                    applied++;
                    showLoader('Applying fix ' + applied + ' of ' + total + '…');

                    if (isWiley()) {
                        fixes[k].done = await applyWileyFix(context, para, issue);
                        await context.sync();
                        para.load('text');
                        await context.sync();
                    } else if (issue.original && issue.original.length > 250) {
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

        var notApplied = 0;
        if (isWiley()) {
            notApplied = fixable.filter(function(f) { return !f.done; }).length;
            fixable = fixable.filter(function(f) { return f.done; });
        }

        fixable.forEach(function(f) {
            canonicalIssueStore.setIssueStatus(f.key, 'resolved', { resolved_by: 'batch_accept' });
            logAudit(f.issue, 'ACCEPTED', f.issue.corrected);
        });

        if (docValidationStatus === 'validated') {
            docValidationStatus = 'stale';
        }

        hideLoader();
        syncIssuesFromStore();

        var summaryParts = ['✅ ' + fixable.length + ' fix(es) applied.'];
        if (notApplied > 0) summaryParts.push(notApplied + ' could not be applied (edit these in Word).');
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

// ── Wiley (ACT) support ──────────────────────────────────
function isWiley() {
    return String(currentProfile || '').indexOf('wiley') === 0;
}

function supportsWordApi14() {
    return !!(Office.context.requirements && Office.context.requirements.isSetSupported('WordApi', '1.4'));
}

// Wiley live files are edited with Track Changes on.
function enableTrackChanges(context) {
    if (supportsWordApi14()) context.document.changeTrackingMode = 'TrackAll';
}

// Word's heading styles: "heading 1", the Wiley template's "1 hd", "Section hd". Not table headings.
function isHeadingStyle(name) {
    return /^(heading [1-9]|[1-9] ?hd|\[[1-9]a hd\]|(sub)?section hd)$/i.test(String(name || '').trim());
}

function headingTexts(paragraphs) {
    return paragraphs.filter(function(p) { return p.isHeading; }).map(function(p) { return p.cleanText; });
}

function wileyParagraphList(paragraphsData, total) {
    var list = [];
    for (var i = 0; i < total; i++) list.push('');
    paragraphsData.forEach(function(p) { list[p.globalIndex] = p.rawText; });
    return list;
}

// Track Changes "For Everyone" from the moment Wiley work starts, so hand edits are tracked too.
async function startWileyTracking() {
    if (!isWiley() || typeof Word === 'undefined') return;
    try {
        await Word.run(async function(context) {
            enableTrackChanges(context);
            await context.sync();
        });
    } catch (e) {
        console.warn(e);
        setStatus('Could not turn on Track Changes. Please turn it on (For Everyone) before editing.');
    }
}

function isAuthorQueryRule(issue) {
    var rule = String(issue.rule_id || '');
    return rule.indexOf('WILEY_AQ_') === 0 || rule === 'AUTHOR_QUERY';
}

/**
 * Replaces only the characters that differ, so superscripts, subscripts and italics
 * around them survive. Returns false (and changes nothing) for equation text.
 */
// Equations, MathType objects and pictures are invisible in paragraph.text.
function hasEmbeddedObject(ooxml) {
    return /<(m:oMath|w:object|w:drawing|w:pict)[\s>\/]/.test(ooxml);
}

// An object reads as blank text, so it looks like a double space or a space before punctuation.
async function dropObjectSpacing(issues) {
    var spacing = function(i) {
        return (i.rule_id === 'WILEY_MULTIPLE_SPACES' || i.rule_id === 'WILEY_SPACE_BEFORE_PUNCT') &&
            i.global_para_index >= 0;
    };
    if (!isWiley() || !issues.some(spacing)) return issues;
    try {
        var blocked = {};
        await Word.run(async function(context) {
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('text');
            await context.sync();
            var read = {};
            issues.filter(spacing).forEach(function(i) {
                var p = paragraphs.items[i.global_para_index];
                if (p && !read[i.global_para_index]) read[i.global_para_index] = p.getOoxml();
            });
            await context.sync();
            Object.keys(read).forEach(function(k) {
                var body = read[k].value.split('<w:body>')[1] || read[k].value;
                if (hasEmbeddedObject(body.split('</w:body>')[0])) blocked[k] = true;
            });
        });
        return issues.filter(function(i) { return !spacing(i) || !blocked[i.global_para_index]; });
    } catch (e) {
        // If the paragraphs cannot be checked, hide spacing findings rather than risk an object.
        console.warn('Could not check for embedded objects:', e);
        return issues.filter(function(i) { return !spacing(i); });
    }
}

async function applyWileyFix(context, para, issue) {
    var range = await findExactRange(context, para, issue);
    if (!range) return false;
    range.load('text');
    var ooxml = range.getOoxml();
    await context.sync();
    var body = ooxml.value.split('<w:body>')[1] || ooxml.value;
    if (hasEmbeddedObject(body.split('</w:body>')[0])) return false;

    var before = range.text;
    var plain = function(t) {
        return String(t || '').trim().toLowerCase()
            .replace(/[\u2018\u2019]/g, "'").replace(/[\u201C\u201D]/g, '"').replace(/[\u2013\u2014]/g, '-');
    };
    if (plain(before) !== plain(issue.original)) return false;
    var after = (issue.corrected || '').trim();
    if (before === after) return true;

    var start = 0;
    while (start < before.length && start < after.length && before[start] === after[start]) start++;
    var tail = 0;
    while (tail < before.length - start && tail < after.length - start &&
           before[before.length - 1 - tail] === after[after.length - 1 - tail]) tail++;

    var chars = range.search('?', { matchWildcards: true });
    chars.load('items');
    await context.sync();
    if (chars.items.length !== before.length) {
        range.insertText(after, 'Replace');
        return true;
    }

    var end = before.length - tail;            // first unchanged character of the tail
    var middle = after.slice(start, after.length - tail);
    if (end > start) {
        chars.items[start].expandTo(chars.items[end - 1]).insertText(middle, 'Replace');
    } else if (start > 0) {
        chars.items[start - 1].insertText(middle, 'After');
    } else {
        chars.items[0].insertText(middle, 'Before');
    }
    return true;
}

async function addQueryComment(key) {
    var issue = canonicalIssueStore.getIssue(key);
    if (!issue) return;
    if (!supportsWordApi14()) {
        setStatus('This version of Word cannot add comments from an add-in. Please add the query by hand.');
        return;
    }
    var query = String(issue.message || '').replace(/^(AU|Author):\s*/, 'AU: ');
    if (query.indexOf('AU: ') !== 0) query = 'AU: ' + query;
    try {
        var added = false;
        var author = '';
        await Word.run(async function(context) {
            var paragraphs = context.document.body.paragraphs;
            paragraphs.load('text');
            await context.sync();
            var para = findTargetParagraph(paragraphs, issue);
            if (!para) return;
            var range = issue.original ? await findExactRange(context, para, issue) : null;
            var comment = (range || para.getRange('Content')).insertComment(query);
            comment.load('authorName');
            await context.sync();
            author = comment.authorName || '';
            added = true;
        });
        if (!added) {
            setStatus('⚠️ Could not find the text for this query.');
            return;
        }
        canonicalIssueStore.setIssueStatus(key, 'resolved', { resolved_by: 'query_added' });
        logAudit(issue, 'QUERY_ADDED', query);
        syncIssuesFromStore();
        // An add-in cannot set the author name, only report it.
        if (isWiley() && author && author !== 'CE') {
            setStatus('⚠️ Comment added as "' + author + '". In Word, File > Options > General: set User name to CE and tick "Always use these values".');
        }
    } catch (e) {
        console.error(e);
        setStatus('Could not add the comment: ' + (e.message || e));
    }
}

// Runs one Word step. A failure is recorded with its cause and does not stop the rest.
async function wordStep(context, label, queue, problems) {
    try {
        var value = queue();
        await context.sync();
        return { ok: true, value: value };
    } catch (e) {
        var where = e.debugInfo && e.debugInfo.errorLocation ? ' at ' + e.debugInfo.errorLocation : '';
        console.warn(label, e, e.debugInfo);
        problems.push(label + ' (' + (e.code || e.message) + where + ')');
        return { ok: false };
    }
}

// ── Wiley: review formatting changes before they are made ────────────────
// Nothing in the document is edited until the copyeditor presses Apply.
var wileyReview = { title: '', note: '', cards: [] };

async function loadParagraphs(context) {
    var paragraphs = context.document.body.paragraphs;
    paragraphs.load('text');
    await context.sync();
    return paragraphs.items;
}

// The paragraph a card was made from, even if paragraphs were added above it since.
function cardParagraph(items, card) {
    if (items[card.index] && items[card.index].text === card.text) return items[card.index];
    var same = items.filter(function(p) { return p.text === card.text; });
    return same.length === 1 ? same[0] : null;
}

async function postJson(path, body) {
    var response = await fetch(API_BASE + path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
    });
    if (!response.ok) throw new Error('Server returned ' + response.status);
    return response.json();
}

function wordError(e) {
    return (e.message || e) +
        (e.debugInfo && e.debugInfo.errorLocation ? ' at ' + e.debugInfo.errorLocation : '');
}

function segmentsHtml(segments) {
    return (segments || []).map(function(s) {
        return s[1] ? '<i>' + escHtml(s[0]) + '</i>' : escHtml(s[0]);
    }).join('');
}

async function checkEquations() {
    var button = document.getElementById('btn-equations');
    if (button) button.disabled = true;
    setStatus('Checking equations…');
    var problems = [], cards = [], total = 0;
    try {
        await Word.run(async function(context) {
            var items = await loadParagraphs(context);
            var request = function(i) { return { index: i, ooxml: items[i].getOoxml() }; };
            var found = [], unread = 0;
            // Read every paragraph's OOXML. If a chunk fails, read it one paragraph at a time.
            for (var first = 0; first < items.length; first += 20) {
                var last = Math.min(first + 20, items.length);
                var chunk = await wordStep(context, 'reading paragraphs', function() {
                    var list = [];
                    for (var i = first; i < last; i++) list.push(request(i));
                    return list;
                }, []);
                var read = chunk.ok ? chunk.value : [];
                if (!chunk.ok) {
                    for (var k = first; k < last; k++) {
                        var one = await wordStep(context, 'reading', function() { return request(k); }, []);
                        if (one.ok) read.push(one.value); else unread++;
                    }
                }
                read.forEach(function(p) {
                    if (p.ooxml.value.indexOf('<m:oMath') !== -1) found.push(p);
                });
                setStatus('Checking equations… paragraph ' + last + ' of ' + items.length);
            }
            if (unread) problems.push(unread + ' paragraph(s) could not be read');
            total = found.length;

            for (var n = 0; n < found.length; n++) {
                var index = found[n].index;
                var result = (await postJson('/wiley/equations',
                    { items: [{ index: index, ooxml: found[n].ooxml.value }] })).results[0];
                if (!result) continue;
                if (result.error) problems.push('paragraph ' + (index + 1) + ': ' + result.error);
                if (result.ooxml || result.queries.length) {
                    cards.push({
                        kind: 'equation', index: index, text: items[index].text,
                        changes: result.ooxml ? result.changes : [], queries: result.queries.map(function(q) {
                            return { text: q, added: false };
                        })
                    });
                }
            }
        });

        wileyReview = {
            title: 'Equations',
            note: total ? total + ' paragraph(s) with Word equations checked.' : '',
            cards: cards
        };
        renderReview();
        var message = !total ? 'No Word equations found in this document.'
            : (cards.length ? cards.length + ' equation paragraph(s) to review. Nothing has been changed yet.'
                            : total + ' equation paragraph(s) checked. No changes needed.');
        if (problems.length) message += ' Problems: ' + problems.slice(0, 3).join(' | ');
        setStatus(message);
    } catch (e) {
        console.error(e);
        setStatus('Error checking equations: ' + wordError(e));
    } finally {
        if (button) button.disabled = false;
    }
}

// The exact characters an action is about, or null.
async function actionRange(context, paragraph, action) {
    var whole = paragraph.search(action.find, { matchCase: true });
    whole.load('items');
    await context.sync();
    var range = whole.items[action.nth];
    if (!range) return null;
    if (action.sub) {
        var parts = range.search(action.sub, { matchCase: true });
        parts.load('items');
        await context.sync();
        range = parts.items[action.sub_nth];
    }
    if (!range) return null;
    range.font.load('italic,bold,subscript,superscript');
    await context.sync();
    return range;
}

// False when the document is already right, or the action does not apply to it.
function actionNeeded(action, font) {
    if (action.only_superscript) return font.superscript === true;
    if (action.always) return true;
    return Object.keys(action.format).some(function(k) { return font[k] !== action.format[k]; });
}

async function checkFormatting() {
    var button = document.getElementById('btn-formatting');
    if (button) button.disabled = true;
    setStatus('Checking formatting…');
    var cards = [];
    try {
        await Word.run(async function(context) {
            var items = await loadParagraphs(context);
            var actions = (await postJson('/wiley/formatting',
                { paragraphs: items.map(function(p) { return p.text; }) })).actions;
            var byParagraph = {};
            for (var i = 0; i < actions.length; i++) {
                var action = actions[i];
                if (!items[action.index]) continue;
                var range = null, needed = false;
                try {
                    range = await actionRange(context, items[action.index], action);
                    needed = !!range && actionNeeded(action, range.font);
                } catch (e) { continue; }  // one unreadable range must not stop the whole check
                if (!needed) continue;
                var card = byParagraph[action.index];
                if (!card) {
                    card = byParagraph[action.index] = {
                        kind: 'formatting', index: action.index, text: items[action.index].text,
                        actions: [], queries: []
                    };
                    cards.push(card);
                }
                action.checked = true;
                card.actions.push(action);
                if (i % 20 === 0) setStatus('Checking formatting… ' + i + ' of ' + actions.length);
            }
        });
        cards.sort(function(a, b) { return a.index - b.index; });
        wileyReview = { title: 'Formatting', note: '', cards: cards };
        renderReview();
        setStatus(cards.length ? cards.length + ' paragraph(s) to review. Nothing has been changed yet.'
                               : 'No formatting changes needed.');
    } catch (e) {
        console.error(e);
        setStatus('Error checking formatting: ' + wordError(e));
    } finally {
        if (button) button.disabled = false;
    }
}

async function trackedEdit(card, edit) {
    var done = false;
    await Word.run(async function(context) {
        if (!supportsWordApi14()) throw new Error('Track Changes could not be turned on, so nothing was edited.');
        enableTrackChanges(context);
        await context.sync();
        var paragraph = cardParagraph(await loadParagraphs(context), card);
        if (!paragraph) throw new Error('This paragraph has changed since the check. Run the check again.');
        await edit(context, paragraph);
        await context.sync();
        done = true;
    });
    return done;
}

async function applyReviewCard(card) {
    if (card.state) return;
    card.state = 'applying';
    renderReview();
    try {
        await trackedEdit(card, async function(context, paragraph) {
            if (card.kind === 'equation') {
                var ooxml = paragraph.getOoxml();
                await context.sync();
                var result = (await postJson('/wiley/equations',
                    { items: [{ index: card.index, ooxml: ooxml.value }] })).results[0];
                if (result && result.ooxml) paragraph.getRange('Content').insertOoxml(result.ooxml, 'Replace');
                return;
            }
            // Find every range before editing: replacing a marker changes the later counts.
            var targets = [];
            var chosen = card.actions.filter(function(a) { return a.checked; });
            for (var i = 0; i < chosen.length; i++) {
                var range = await actionRange(context, paragraph, chosen[i]);
                if (!range) throw new Error('Could not find “' + chosen[i].find + '”. Run the check again.');
                targets.push({ action: chosen[i], range: range });
            }
            targets.forEach(function(t) {
                if (t.action.replace) {
                    var inserted = t.range.insertText(t.action.replace, 'Replace');
                    Object.keys(t.action.format || {}).forEach(function(k) { inserted.font[k] = t.action.format[k]; });
                    if (t.action.clear_superscript) inserted.font.superscript = false;
                } else Object.keys(t.action.format).forEach(function(k) { t.range.font[k] = t.action.format[k]; });
            });
        });
        card.state = 'applied';
        setStatus('Applied as a tracked change.');
    } catch (e) {
        console.error(e);
        card.state = '';
        card.error = wordError(e);
        setStatus('Could not apply: ' + card.error);
    }
    renderReview();
}

async function showReviewCard(card) {
    try {
        await Word.run(async function(context) {
            var paragraph = cardParagraph(await loadParagraphs(context), card);
            if (!paragraph) throw new Error('This paragraph has changed since the check.');
            paragraph.getRange('Content').select();
            await context.sync();
        });
    } catch (e) {
        setStatus(wordError(e));
    }
}

async function commentReviewCard(card, query) {
    if (query.added) return;
    try {
        var author = '';
        await Word.run(async function(context) {
            if (!supportsWordApi14()) throw new Error('This version of Word cannot add comments from an add-in.');
            var paragraph = cardParagraph(await loadParagraphs(context), card);
            if (!paragraph) throw new Error('This paragraph has changed since the check.');
            var comment = paragraph.getRange('Content').insertComment(query.text);
            comment.load('authorName');
            await context.sync();
            author = comment.authorName || '';
        });
        query.added = true;
        setStatus(author && author !== 'CE' ? '⚠️ Comment added as "' + author + '", not CE.' : 'Comment added.');
    } catch (e) {
        setStatus('Could not add the comment: ' + wordError(e));
    }
    renderReview();
}

// Show how an item looks before and after.
function formattedHtml(action, after) {
    var tag = action.format.subscript ? 'sub' : action.format.superscript ? 'sup' : '';
    if (action.replace && action.clear_superscript) {
        return after ? escHtml(action.replace) : '<sup>' + escHtml(action.find) + '</sup>';
    }
    if (action.replace && action.sub && action.format && action.format.superscript) {
        var cut = action.find.indexOf(action.sub);
        var rest = after ? action.replace : action.sub;
        return escHtml(action.find.slice(0, cut)) + '<sup>' + escHtml(rest) + '</sup>' +
            escHtml(action.find.slice(cut + action.sub.length));
    }
    if (action.replace) return '<sup>' + escHtml(after ? action.replace : action.find) + '</sup>';
    if (tag) {
        if (!after) return escHtml(action.find);
        var at = -1;
        for (var i = 0; i <= action.sub_nth; i++) at = action.find.indexOf(action.sub, at + 1);
        return escHtml(action.find.slice(0, at)) + '<' + tag + '>' + escHtml(action.sub) + '</' + tag + '>' +
            escHtml(action.find.slice(at + action.sub.length));
    }
    if (action.format.bold === false) return after ? escHtml(action.find) : '<b>' + escHtml(action.find) + '</b>';
    var italic = after ? action.format.italic : !action.format.italic;
    return italic ? '<i>' + escHtml(action.find) + '</i>' : escHtml(action.find);
}

function reviewRow(before, after) {
    return '<div class="review-diff"><span class="review-label">Before</span><span class="review-math">' + before +
        '</span></div><div class="review-diff"><span class="review-label">After</span><span class="review-math">' +
        after + '</span></div>';
}

function renderReview() {
    var box = document.getElementById('review-container');
    if (!box) return;
    box.innerHTML = '';
    if (!wileyReview.cards.length) return;
    var open = wileyReview.cards.filter(function(c) { return !c.state && hasEdit(c); });

    var head = document.createElement('div');
    head.className = 'review-head';
    head.innerHTML = '<strong>' + escHtml(wileyReview.title) + ' review</strong><span class="review-buttons">' +
        (open.length ? '<button class="btn-action accept" data-review="all">✔ Apply all (' + open.length + ')</button>' : '') +
        '<button class="btn-action dismiss" data-review="close">✕ Close</button></span>';
    box.appendChild(head);
    head.querySelector('[data-review="close"]').addEventListener('click', clearReview);
    var all = head.querySelector('[data-review="all"]');
    if (all) all.addEventListener('click', async function() {
        all.disabled = true;
        for (var i = 0; i < open.length; i++) await applyReviewCard(open[i]);
        var failed = open.filter(function(c) { return c.state !== 'applied'; }).length;
        setStatus((open.length - failed) + ' applied as tracked changes' + (failed ? ', ' + failed + ' failed.' : '.'));
    });

    wileyReview.cards.forEach(function(card) {
        var el = document.createElement('div');
        el.className = 'issue-card severity-warning review-card';
        var body = '';
        if (card.kind === 'equation') {
            card.changes.forEach(function(c) {
                body += '<div class="issue-msg">' + escHtml(c.changes.join('; ')) + '</div>' +
                    reviewRow(segmentsHtml(c.before), segmentsHtml(c.after));
            });
        } else {
            card.actions.forEach(function(a, i) {
                body += '<label class="review-action"><input type="checkbox" data-check="' + i + '"' +
                    (a.checked ? ' checked' : '') + (card.state ? ' disabled' : '') + '> ' + escHtml(a.label) +
                    '</label>' + reviewRow(formattedHtml(a, false), formattedHtml(a, true));
            });
        }
        card.queries.forEach(function(q, i) {
            body += '<div class="issue-msg">' + escHtml(q.text) + '</div>' +
                '<button class="btn-action edit" data-query="' + i + '"' + (q.added ? ' disabled' : '') + '>' +
                (q.added ? '✔ Comment added' : '💬 Add comment') + '</button>';
        });
        var buttons = '<button class="btn-action edit" data-do="show">🔍 Show</button>';
        if (card.state === 'applied') buttons += '<span class="badge badge-status-resolved">Applied</span>';
        else if (card.state === 'skipped') buttons += '<span class="badge badge-status-dismissed">Skipped</span>';
        else if (card.state === 'applying') buttons += '<span>Applying…</span>';
        else if (hasEdit(card)) buttons += '<button class="btn-action accept" data-do="apply">✔ Apply</button>' +
            '<button class="btn-action dismiss" data-do="skip">✕ Skip</button>';

        el.innerHTML = '<div class="issue-header"><span class="issue-rule">Paragraph ' + (card.index + 1) +
            '</span></div><div class="review-context">' + escHtml(card.text.slice(0, 120)) + '</div>' + body +
            (card.error && !card.state ? '<div class="issue-msg">⚠️ ' + escHtml(card.error) + '</div>' : '') +
            '<div class="card-actions">' + buttons + '</div>';

        el.querySelectorAll('[data-check]').forEach(function(box2) {
            box2.addEventListener('change', function() {
                card.actions[+box2.getAttribute('data-check')].checked = box2.checked;
            });
        });
        el.querySelectorAll('[data-query]').forEach(function(b) {
            b.addEventListener('click', function() { commentReviewCard(card, card.queries[+b.getAttribute('data-query')]); });
        });
        el.querySelectorAll('[data-do]').forEach(function(b) {
            b.addEventListener('click', function() {
                var what = b.getAttribute('data-do');
                if (what === 'show') showReviewCard(card);
                if (what === 'apply') { card.error = ''; applyReviewCard(card); }
                if (what === 'skip') { card.state = 'skipped'; renderReview(); }
            });
        });
        box.appendChild(el);
    });
}

function hasEdit(card) {
    return card.kind === 'equation' ? card.changes.length > 0 : card.actions.length > 0;
}

function clearReview() {
    wileyReview = { title: '', note: '', cards: [] };
    renderReview();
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
    if (!issue) return;
    fetch(API_BASE + '/audit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            rule_id:   issue.rule_id || 'UNKNOWN',
            action:    action || 'UNKNOWN',
            original:  issue.original || '',
            suggested: issue.corrected || '',
            applied:   appliedText || ''
        })
    }).catch(console.error);
}

// Global scope mapping for inline onchange attributes & test harnesses
window.setProfile = setProfile;
window.setLanguage = setLanguage;
window.computeSafeBatches = computeSafeBatches;
window.analyzeEntireDocument = analyzeEntireDocument;
window.analyzeSelection = analyzeSelection;
window.analyzeDocument = analyzeEntireDocument;
window.updateBatchProgress = updateBatchProgress;
window.hideBatchProgress = hideBatchProgress;
window.sendBatchWithRetry = sendBatchWithRetry;
window.resolveIssueByKey = resolveIssueByKey;
window.dismissIssueByKey = dismissIssueByKey;
window.reopenIssueByKey = reopenIssueByKey;
window.resolveIssue = resolveIssue;
window.dismissIssue = dismissIssue;
window.applyFixByKey = applyFixByKey;
window.applyFix = applyFix;
window.ignoreFix = ignoreFix;
window.acceptAll = acceptAll;
window.syncIssuesFromStore = syncIssuesFromStore;
window.updateCategoryCounts = updateCategoryCounts;
window.updateSummaryBar = updateSummaryBar;
window.canonicalIssueStore = canonicalIssueStore;
window.issueStore = canonicalIssueStore;
window.normalizeDocText = normalizeDocText;
window.findTargetParagraph = findTargetParagraph;
window.navigateToIssue = navigateToIssue;

