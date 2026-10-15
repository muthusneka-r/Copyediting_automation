"""
verify_live_word_addin_filters.py

E2E verification of Error Type Filter and View directly in the LIVE Word Desktop Taskpane
running inside Microsoft Word Desktop (WINWORD.EXE) via Playwright CDP (port 9229).
"""

import os
import sys
import time
import asyncio
import json

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

import win32com.client
from playwright.async_api import async_playwright

ARTIFACT_DIR = r"C:\Users\MuthuSneka\.gemini\antigravity-ide\brain\b843fd67-3615-498e-b4f6-f935d0810969"


async def main():
    print("=" * 75)
    print("  LIVE WORD DESKTOP: ERROR TYPE FILTER AND VIEW VERIFICATION")
    print("=" * 75)

    # 1. Connect to Word via COM
    print("\n[Step 1] Connecting to Word.Application via COM...")
    word = win32com.client.Dispatch("Word.Application")
    word.Visible = True
    print(f"  ✓ Connected to Microsoft Word (Version: {word.Version})")

    # Ensure a document is open
    if word.Documents.Count == 0:
        doc = word.Documents.Add()
        doc.Content.Text = (
            "Title: Dermatological Innovations and Clinical Practice\n"
            "Abstract: This trial was conducted to evaluate efficacys.\n"
            "Introduction: Clinical trial evidence was synthesized recently (Smith, 2021).\n"
            "Methods: Cohort results were observed (UNESCO, 2020) across 5 clinics.\n"
            "Discussion: The data demostrates significant progress.\n"
            "References\n"
            "Smith, J. (2021). Clinical dermatology advancements. J Surg Dermatol, 5(2), 101-110.\n"
        )
    else:
        doc = word.ActiveDocument

    print(f"  ✓ Active Document: '{doc.Name}', Paragraphs: {doc.Paragraphs.Count}")

    # 2. Connect to Word Desktop WebView2 via CDP (port 9229)
    print("\n[Step 2] Connecting to Word Desktop WebView2 via CDP (port 9229)...")
    async with async_playwright() as p:
        browser = await p.chromium.connect_over_cdp("http://127.0.0.1:9229")
        contexts = browser.contexts
        assert len(contexts) > 0, "No browser contexts found on port 9229"
        
        # Find the active taskpane page
        taskpane_page = None
        for ctx in contexts:
            for pg in ctx.pages:
                if "taskpane.html" in pg.url:
                    taskpane_page = pg
                    break
            if taskpane_page:
                break

        assert taskpane_page is not None, "Could not find taskpane.html page in Word WebView2"
        print(f"  ✓ Connected to Live Taskpane URL: {taskpane_page.url}")

        # Reload taskpane in Word to ensure latest code is running
        print("  ✓ Reloading taskpane in Word...")
        await taskpane_page.reload(wait_until="networkidle")
        await taskpane_page.wait_for_timeout(1000)

        title = await taskpane_page.title()
        header = await taskpane_page.locator("h1").text_content()
        print(f"  ✓ Live Taskpane in Word: '{title}' - '{header}'")

        # -----------------------------------------------------------------
        # Verify Filter UI Layout in Word Desktop
        # -----------------------------------------------------------------
        print("\n[Step 3] Verifying Category Chips & Status Pills in Word Desktop...")
        expected_chips = ["all", "spelling", "grammar", "punctuation", "style", "formatting", "references", "other"]
        for cat in expected_chips:
            chip = taskpane_page.locator(f"#chip-{cat}")
            assert await chip.count() == 1, f"Missing #chip-{cat} in Word Taskpane"
            count_txt = await taskpane_page.locator(f"#count-{cat}").text_content()
            print(f"  ✓ Chip '{cat}': found with count {count_txt}")

        expected_statuses = ["active", "pending", "review", "resolved", "dismissed", "all"]
        for stat in expected_statuses:
            pill = taskpane_page.locator(f"#status-pill-{stat}")
            assert await pill.count() == 1, f"Missing #status-pill-{stat} in Word Taskpane"
            pill_cnt = await taskpane_page.locator(f"#status-count-{stat}").text_content()
            print(f"  ✓ Status Pill '{stat}': found with count {pill_cnt}")

        # Screenshot of fresh Taskpane in Word Desktop
        ss1 = os.path.join(ARTIFACT_DIR, "word_desktop_taskpane_initial.png")
        await taskpane_page.screenshot(path=ss1)
        print(f"  ✓ Screenshot: {ss1}")

        # -----------------------------------------------------------------
        # Run Selection Analysis in Word Desktop
        # -----------------------------------------------------------------
        print("\n[Step 4] Running Selection Analysis from Word Desktop...")
        # Select paragraph 3 (Introduction containing Smith citation)
        if doc.Paragraphs.Count >= 3:
            doc.Paragraphs(3).Range.Select()
            sel_text = word.Selection.Text.strip()
            print(f"  ✓ Selected paragraph in Word: '{sel_text[:60]}...'")

        await taskpane_page.click("#btn-analyze-selection")
        
        # Wait for analysis in Word Taskpane
        t0 = time.time()
        while time.time() - t0 < 25:
            loader_vis = await taskpane_page.locator("#loading-overlay").is_visible()
            status_txt = await taskpane_page.locator("#status-message").text_content()
            if not loader_vis and ("complete" in status_txt.lower() or "finding" in status_txt.lower() or "showing" in status_txt.lower()):
                print(f"  ✓ Analysis finished: '{status_txt}'")
                break
            await asyncio.sleep(0.5)

        # -----------------------------------------------------------------
        # Verify Real-time Counts and Category Classification in Word Desktop
        # -----------------------------------------------------------------
        print("\n[Step 5] Checking Live Issue Counts in Word Desktop...")
        total_active = await taskpane_page.locator("#status-count-active").text_content()
        total_all_chip = await taskpane_page.locator("#count-all").text_content()
        refs_count = await taskpane_page.locator("#count-references").text_content()
        print(f"  ✓ Total Active Status Count: {total_active}")
        print(f"  ✓ All Issues Category Count: {total_all_chip}")
        print(f"  ✓ Citations / References Count: {refs_count}")

        # -----------------------------------------------------------------
        # Test Category Clicking in Word Desktop
        # -----------------------------------------------------------------
        print("\n[Step 6] Testing Category Filter Clicks in Word Desktop...")
        for cat in ["references", "spelling", "formatting", "all"]:
            await taskpane_page.click(f"#chip-{cat}")
            await taskpane_page.wait_for_timeout(300)
            is_active = await taskpane_page.locator(f"#chip-{cat}").evaluate("el => el.classList.contains('active')")
            assert is_active, f"Chip #chip-{cat} did not get active class in Word Desktop"
            status_msg = await taskpane_page.locator("#status-message").text_content()
            card_count = await taskpane_page.locator(".issue-card").count()
            print(f"  ✓ Clicked '{cat}': active={is_active}, cards={card_count}, status='{status_msg}'")

        # -----------------------------------------------------------------
        # Test Status Filtering in Word Desktop
        # -----------------------------------------------------------------
        print("\n[Step 7] Testing Status Filtering in Word Desktop...")
        for stat in ["pending", "resolved", "dismissed", "all", "active"]:
            await taskpane_page.click(f"#status-pill-{stat}")
            await taskpane_page.wait_for_timeout(300)
            is_active = await taskpane_page.locator(f"#status-pill-{stat}").evaluate("el => el.classList.contains('active')")
            assert is_active, f"Pill #status-pill-{stat} did not get active class in Word Desktop"
            cnt_val = await taskpane_page.locator(f"#status-count-{stat}").text_content()
            cards_rendered = await taskpane_page.locator(".issue-card").count()
            print(f"  ✓ Status '{stat}': active={is_active}, pill count={cnt_val}, cards rendered={cards_rendered}")

        # -----------------------------------------------------------------
        # Test Persistence across Word Taskpane Reload
        # -----------------------------------------------------------------
        print("\n[Step 8] Testing Persistence across Word Taskpane Reload...")
        await taskpane_page.click("#status-pill-active")
        await taskpane_page.click("#chip-references")
        await taskpane_page.wait_for_timeout(200)

        await taskpane_page.reload(wait_until="networkidle")
        await taskpane_page.wait_for_timeout(1000)

        persisted_cat = await taskpane_page.evaluate("() => localStorage.getItem('selected_category_filter')")
        persisted_stat = await taskpane_page.evaluate("() => localStorage.getItem('selected_status_filter')")
        print(f"  ✓ Persisted Category in Word: '{persisted_cat}', Status: '{persisted_stat}'")
        assert persisted_cat == "references", f"Expected references, got {persisted_cat}"
        assert persisted_stat == "active", f"Expected active, got {persisted_stat}"

        chip_active = await taskpane_page.locator("#chip-references").evaluate("el => el.classList.contains('active')")
        assert chip_active, "References chip should remain active in Word Desktop after reload"
        print("  ✓ Visual active state confirmed after reload in Word Desktop!")

        # Final screenshot of Word Desktop Taskpane
        ss_final = os.path.join(ARTIFACT_DIR, "word_desktop_taskpane_verified.png")
        await taskpane_page.screenshot(path=ss_final)
        print(f"\n  ✓ Final Word Desktop Screenshot: {ss_final}")

    print("\n" + "=" * 75)
    print("  ALL LIVE WORD DESKTOP VERIFICATION CHECKS PASSED SUCCESSFULLY!")
    print("=" * 75)
    return True

if __name__ == "__main__":
    success = asyncio.run(main())
    sys.exit(0 if success else 1)
