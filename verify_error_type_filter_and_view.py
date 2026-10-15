import os
import sys
import time
import asyncio
import json

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

from playwright.async_api import async_playwright

ARTIFACT_DIR = r"C:\Users\MuthuSneka\.gemini\antigravity-ide\brain\b843fd67-3615-498e-b4f6-f935d0810969"

async def wait_for_analysis_done(page, timeout=30):
    await page.wait_for_timeout(300)
    t0 = time.time()
    while time.time() - t0 < timeout:
        loader = await page.locator("#loading-overlay").is_visible()
        status = await page.locator("#status-message").text_content()
        if not loader and ("complete" in status.lower() or "failed" in status.lower() or "finding(s)" in status.lower()):
            return status
        await asyncio.sleep(0.4)
    return await page.locator("#status-message").text_content()

async def run_tests():
    print("=" * 80)
    print("  VERIFYING ERROR TYPE FILTER AND VIEW FEATURE ACROSS ALL STANDARDS")
    print("=" * 80)

    results = {
        "passed": [],
        "failed": [],
        "details": {}
    }

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--ignore-certificate-errors"])
        context = await browser.new_context(ignore_https_errors=True, viewport={"width": 430, "height": 950})
        page = await context.new_page()

        page.on("console", lambda m: print(f"  [PAGE CONSOLE] {m.text}") if "error" in m.type else None)
        page.on("pageerror", lambda e: print(f"  [PAGE ERROR] {e}"))

        target_url = "https://localhost:3000/src/test_ui_harness.html"
        print(f"\n[Step 1] Loading Word Add-in: {target_url}...")
        await page.goto(target_url, wait_until="networkidle")
        await page.wait_for_timeout(500)

        # Clear any leftover storage
        await page.evaluate("() => { localStorage.clear(); if (window.canonicalIssueStore) window.canonicalIssueStore.clear(); }")
        await page.reload(wait_until="networkidle")
        await page.wait_for_timeout(500)

        # -------------------------------------------------------------
        # TEST 1: Check 8 Category Chips and 6 Status Pills Exist
        # -------------------------------------------------------------
        print("\n--- Test 1: Category Chips & Status Pills UI Layout ---")
        categories = ["all", "spelling", "grammar", "punctuation", "style", "formatting", "references", "other"]
        for cat in categories:
            chip = page.locator(f"#chip-{cat}")
            count_el = page.locator(f"#count-{cat}")
            assert await chip.count() == 1, f"Missing #chip-{cat}"
            assert await count_el.count() == 1, f"Missing #count-{cat}"
            print(f"  ✓ Found chip #chip-{cat} with count element")

        statuses = ["active", "pending", "review", "resolved", "dismissed", "all"]
        for stat in statuses:
            pill = page.locator(f"#status-pill-{stat}")
            sc_el = page.locator(f"#status-count-{stat}")
            assert await pill.count() == 1, f"Missing #status-pill-{stat}"
            assert await sc_el.count() == 1, f"Missing #status-count-{stat}"
            print(f"  ✓ Found status pill #status-pill-{stat} with count element")

        results["passed"].append("Test 1: Filter Chips & Status Pills Present")

        # -------------------------------------------------------------
        # TEST 2: Populate Issues via Multi-Selection and Analyze Entire Document
        # -------------------------------------------------------------
        print("\n--- Test 2: Accumulating Multi-Selection Issues (UNESCO & Smith) ---")
        # Selection A: UNESCO
        await page.click("#btn-select-a")
        await page.click("#btn-analyze-selection")
        await wait_for_analysis_done(page)

        # Selection B: Smith
        await page.click("#btn-select-b")
        await page.click("#btn-analyze-selection")
        await wait_for_analysis_done(page)

        total_active_str = await page.locator("#status-count-active").text_content()
        total_active = int(total_active_str)
        print(f"  ✓ Total Active after Selection A & B: {total_active}")
        assert total_active >= 2, f"Expected at least 2 active findings, got {total_active}"

        # Check references count
        refs_count_text = await page.locator("#count-references").text_content()
        print(f"  ✓ Citations / References Count: {refs_count_text}")
        assert refs_count_text != "(0)", "Citations / References should show findings from Selection A & B"
        results["passed"].append("Test 2: Selection Findings Categorized Correctly")

        # -------------------------------------------------------------
        # TEST 3: Injected Multi-Category Findings & Accurate Counts
        # -------------------------------------------------------------
        print("\n--- Test 3: Multi-Category Classification (All 7 Categories) ---")
        # Inject known issues across all categories into the canonical store
        test_issues = [
            {"global_para_index": 1, "char_start": 0, "rule_id": "SPELL_001", "original": "teh", "category": "Spelling", "message": "Spelling error", "severity": "Error"},
            {"global_para_index": 1, "char_start": 10, "rule_id": "GRAM_001", "original": "they is", "category": "Grammar", "message": "Grammar agreement", "severity": "Warning"},
            {"global_para_index": 2, "char_start": 5, "rule_id": "PUNCT_COMMA", "original": ",,", "category": "Punctuation", "message": "Double comma", "severity": "Warning"},
            {"global_para_index": 3, "char_start": 0, "rule_id": "STYLE_PASSIVE", "original": "was conducted", "category": "Style", "message": "Passive style", "severity": "Info"},
            {"global_para_index": 4, "char_start": 0, "rule_id": "STRUCT_HEADING", "original": "Heading 1", "category": "Formatting", "message": "Heading style", "severity": "Warning"},
            {"global_para_index": 5, "char_start": 15, "rule_id": "REF_CITATION_EXTRACT", "original": "(Jones, 2022)", "category": "References", "message": "Citation", "is_provisional": True, "validation_outcome": "pending_document_validation"},
            {"global_para_index": 6, "char_start": 2, "rule_id": "NUM_DIGIT", "original": "5", "category": "Other", "message": "Spell out numbers under 10", "severity": "Warning"}
        ]
        await page.evaluate("""(issues) => {
            window.canonicalIssueStore.addOrUpdateSelection(issues, [1, 2, 3, 4, 5, 6], []);
            window.syncIssuesFromStore();
        }""", test_issues)
        await page.wait_for_timeout(300)

        counts = await page.evaluate("() => window.canonicalIssueStore.getCounts('active')")
        print(f"  ✓ Active Counts: {json.dumps(counts['categories'], indent=2)}")

        assert counts['categories']['spelling'] >= 1, "Spelling count should be >= 1"
        assert counts['categories']['grammar'] >= 1, "Grammar count should be >= 1"
        assert counts['categories']['punctuation'] >= 1, "Punctuation count should be >= 1"
        assert counts['categories']['style'] >= 1, "Style count should be >= 1"
        assert counts['categories']['formatting'] >= 1, "Formatting count should be >= 1"
        assert counts['categories']['references'] >= 1, "References count should be >= 1"
        assert counts['categories']['other'] >= 1, "Other count should be >= 1"
        assert counts['categories']['all'] == sum([
            counts['categories']['spelling'],
            counts['categories']['grammar'],
            counts['categories']['punctuation'],
            counts['categories']['style'],
            counts['categories']['formatting'],
            counts['categories']['references'],
            counts['categories']['other']
        ]), "Sum of category counts must equal 'all' count exactly"
        results["passed"].append("Test 3: Multi-Category Balanced Counts")

        # -------------------------------------------------------------
        # TEST 4: Category Filtering Behavior (Click each category)
        # -------------------------------------------------------------
        print("\n--- Test 4: Clicking Category Chips & UI Isolation ---")
        for cat in ["spelling", "grammar", "punctuation", "style", "formatting", "references", "other"]:
            await page.click(f"#chip-{cat}")
            await page.wait_for_timeout(200)

            # Active chip class check
            is_active = await page.locator(f"#chip-{cat}").evaluate("el => el.classList.contains('active')")
            assert is_active, f"Chip #chip-{cat} must have .active class"

            # Check that cards rendered match only that category
            card_badges = await page.locator(".issue-card .badge-category").all_text_contents()
            card_rules = await page.locator(".issue-card .issue-rule").all_text_contents()
            print(f"  ✓ Selected '{cat}': rendered {len(card_rules)} cards ({card_rules[:3]})")

            # Verify no cards from other categories appear
            for rule in card_rules:
                if cat == "spelling":
                    assert "SPELL" in rule or "TYPO" in rule, f"Non-spelling card found: {rule}"
                elif cat == "grammar":
                    assert "GRAM" in rule, f"Non-grammar card found: {rule}"
                elif cat == "punctuation":
                    assert "PUNCT" in rule, f"Non-punctuation card found: {rule}"
                elif cat == "references":
                    assert "REF" in rule or "CITATION" in rule, f"Non-reference card found: {rule}"

        # Click "All Issues"
        await page.click("#chip-all")
        await page.wait_for_timeout(200)
        all_cards_count = await page.locator(".issue-card").count()
        assert all_cards_count == counts['categories']['all'], f"All Issues should show {counts['categories']['all']} cards, got {all_cards_count}"
        print(f"  ✓ 'All Issues' chip restored full active card view ({all_cards_count} cards)")
        results["passed"].append("Test 4: Category Chip Filtering & Isolation")

        # -------------------------------------------------------------
        # TEST 5: Status Filtering Behavior & Empty States
        # -------------------------------------------------------------
        print("\n--- Test 5: Status Filtering (Active, Pending, Review, Resolved, Dismissed, All) ---")
        # 1. Filter by Pending
        await page.click("#status-pill-pending")
        await page.wait_for_timeout(200)
        pending_cards = await page.locator(".issue-card").count()
        assert pending_cards >= 1, "Pending filter should show pending citations"
        print(f"  ✓ Status 'Pending': {pending_cards} cards")

        # 2. Filter by Resolved
        await page.click("#status-pill-resolved")
        await page.wait_for_timeout(200)
        resolved_cards = await page.locator(".issue-card").count()
        resolved_count = int(await page.locator("#status-count-resolved").text_content())
        print(f"  ✓ Status 'Resolved': {resolved_cards} cards (matches count pill: {resolved_count})")
        assert resolved_cards == resolved_count, f"Expected {resolved_count} resolved cards, got {resolved_cards}"

        # 3. Filter by Dismissed (currently 0)
        await page.click("#status-pill-dismissed")
        await page.wait_for_timeout(200)
        dismissed_cards = await page.locator(".issue-card").count()
        dismissed_count = int(await page.locator("#status-count-dismissed").text_content())
        print(f"  ✓ Status 'Dismissed': {dismissed_cards} cards (matches count pill: {dismissed_count})")
        assert dismissed_cards == dismissed_count, f"Expected {dismissed_count} dismissed cards, got {dismissed_cards}"
        if dismissed_cards == 0:
            empty_state_text = await page.locator("#issues-container .empty-state").text_content()
            assert "dismissed" in empty_state_text.lower(), f"Expected dismissed empty state, got {empty_state_text}"
            print("  ✓ Empty state verified for 0 dismissed issues")

        results["passed"].append("Test 5: Status Filter Switching & Empty States")

        # -------------------------------------------------------------
        # TEST 6: Real-time Lifecycle Updates (Resolve, Dismiss, Reopen)
        # -------------------------------------------------------------
        print("\n--- Test 6: Immediate Count Updates on Resolve, Dismiss, Reopen ---")
        # Switch back to Active status, All categories
        await page.click("#status-pill-active")
        await page.click("#chip-all")
        await page.wait_for_timeout(200)

        initial_active = int(await page.locator("#status-count-active").text_content())
        initial_resolved = int(await page.locator("#status-count-resolved").text_content())
        initial_dismissed = int(await page.locator("#status-count-dismissed").text_content())

        # Click Resolve on the first available card
        card_to_resolve = page.locator(".issue-card", has_text="SPELL_001").first
        resolve_btn = card_to_resolve.locator("button[data-action='resolve']")
        await resolve_btn.click()
        await page.wait_for_timeout(300)

        active_after_res = int(await page.locator("#status-count-active").text_content())
        resolved_after_res = int(await page.locator("#status-count-resolved").text_content())
        spelling_count_after_res = await page.locator("#count-spelling").text_content()

        print(f"  ✓ After Resolve: Active {initial_active} -> {active_after_res}, Resolved {initial_resolved} -> {resolved_after_res}")
        assert active_after_res == initial_active - 1, "Active count must decrement by 1"
        assert resolved_after_res == initial_resolved + 1, "Resolved count must increment by 1"

        # Now click Dismiss on another card (GRAM_001)
        card_to_dismiss = page.locator(".issue-card", has_text="GRAM_001").first
        dismiss_btn = card_to_dismiss.locator("button[data-action='dismiss']")
        await dismiss_btn.click()
        await page.wait_for_timeout(300)

        active_after_dis = int(await page.locator("#status-count-active").text_content())
        dismissed_after_dis = int(await page.locator("#status-count-dismissed").text_content())
        print(f"  ✓ After Dismiss: Active {active_after_res} -> {active_after_dis}, Dismissed {initial_dismissed} -> {dismissed_after_dis}")
        assert active_after_dis == active_after_res - 1, "Active count must decrement by 1 on dismiss"
        assert dismissed_after_dis == initial_dismissed + 1, "Dismissed count must increment by 1"

        # Switch to Resolved view and Reopen the resolved issue
        await page.click("#status-pill-resolved")
        await page.wait_for_timeout(200)
        reopen_btn = page.locator(".issue-card", has_text="SPELL_001").first.locator("button[data-action='reopen']")
        await reopen_btn.click()
        await page.wait_for_timeout(300)

        active_after_reopen = int(await page.locator("#status-count-active").text_content())
        resolved_after_reopen = int(await page.locator("#status-count-resolved").text_content())
        print(f"  ✓ After Reopen: Active -> {active_after_reopen}, Resolved -> {resolved_after_reopen}")
        assert active_after_reopen == active_after_dis + 1, "Active count must increment on reopen"
        assert resolved_after_reopen == resolved_after_res - 1, "Resolved count must decrement on reopen"

        results["passed"].append("Test 6: Real-time Lifecycle Updates (Resolve/Dismiss/Reopen)")

        # -------------------------------------------------------------
        # TEST 7: Filter Persistence Across Page Reload
        # -------------------------------------------------------------
        print("\n--- Test 7: Filter Persistence Across Reload & Navigation ---")
        # Set category to Punctuation and status to Active
        await page.click("#status-pill-active")
        await page.click("#chip-punctuation")
        await page.wait_for_timeout(200)

        # Reload the page
        print("  ✓ Reloading taskpane...")
        await page.reload(wait_until="networkidle")
        await page.wait_for_timeout(500)

        # Verify persisted state
        stored_cat = await page.evaluate("() => localStorage.getItem('selected_category_filter')")
        stored_stat = await page.evaluate("() => localStorage.getItem('selected_status_filter')")
        print(f"  ✓ Restored filters from storage: Category='{stored_cat}', Status='{stored_stat}'")
        assert stored_cat == "punctuation", f"Expected punctuation, got {stored_cat}"
        assert stored_stat == "active", f"Expected active, got {stored_stat}"

        # Verify active visual class
        punct_active = await page.locator("#chip-punctuation").evaluate("el => el.classList.contains('active')")
        stat_active = await page.locator("#status-pill-active").evaluate("el => el.classList.contains('active')")
        assert punct_active, "Punctuation chip should retain .active class after reload"
        assert stat_active, "Active status pill should retain .active class after reload"

        results["passed"].append("Test 7: Filter Persistence Across Reload")

        # -------------------------------------------------------------
        # TEST 8: Multi-Standard Verification across JSD, Sage India, UniSC
        # -------------------------------------------------------------
        print("\n--- Test 8: Testing All Three Journal Profiles ---")
        profiles = [
            ("sage_india.json", "Sage India"),
            ("jsd.json", "JSD"),
            ("unisc_risepoint.json", "UniSC / Risepoint")
        ]

        for prof_file, prof_name in profiles:
            await page.select_option("#profile-select", prof_file)
            await page.wait_for_timeout(300)
            sel_val = await page.locator("#profile-select").input_value()
            assert sel_val == prof_file, f"Profile selector failed for {prof_name}"
            # Check filter panel still intact
            chip_count = await page.locator(".check-chip").count()
            pill_count = await page.locator(".status-pill").count()
            assert chip_count == 8, f"Expected 8 chips under {prof_name}, found {chip_count}"
            assert pill_count == 6, f"Expected 6 pills under {prof_name}, found {pill_count}"
            print(f"  ✓ Profile '{prof_name}' ({prof_file}): filters and state fully operational")

        results["passed"].append("Test 8: Multi-Standard Profile Compatibility (JSD, Sage, UniSC)")

        # Screenshot of the completed feature
        screenshot_final = os.path.join(ARTIFACT_DIR, "error_type_filter_and_view_verified.png")
        await page.screenshot(path=screenshot_final)
        print(f"\n  ✓ Final Screenshot saved to: {screenshot_final}")

        await browser.close()

    print("\n" + "=" * 80)
    print("  VERIFICATION SUMMARY")
    print("=" * 80)
    print(f"  Total Passed: {len(results['passed'])} / {len(results['passed']) + len(results['failed'])}")
    for t in results['passed']:
        print(f"  [PASS] {t}")
    if results['failed']:
        for f in results['failed']:
            print(f"  [FAIL] {f}")
        return False
    return True

if __name__ == "__main__":
    success = asyncio.run(run_tests())
    sys.exit(0 if success else 1)
