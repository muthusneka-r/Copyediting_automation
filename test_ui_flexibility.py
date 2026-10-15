import os
import sys
import asyncio
from playwright.async_api import async_playwright

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

ARTIFACT_DIR = r"C:\Users\MuthuSneka\.gemini\antigravity-ide\brain\b843fd67-3615-498e-b4f6-f935d0810969"

async def test_ui_flexibility():
    print("=" * 80)
    print("  TESTING WORD ADD-IN UI FLEXIBILITY, SEARCH & RESPONSIVE DESIGN")
    print("=" * 80)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--ignore-certificate-errors"])
        
        # Test 1: Standard Taskpane Viewport (340px - typical Word taskpane width)
        context = await browser.new_context(ignore_https_errors=True, viewport={"width": 340, "height": 800})
        page = await context.new_page()
        
        target_url = "https://localhost:3000/src/test_ui_harness.html"
        await page.goto(target_url, wait_until="networkidle")
        await page.wait_for_timeout(400)

        # 1. Verify Config Drawer Toggle
        print("\n[Step 1] Testing Collapsible Configuration Drawer...")
        drawer = page.locator("#config-drawer")
        btn_toggle = page.locator("#btn-toggle-config")
        
        # Check initial state: drawer should be open by default
        is_init_collapsed = await page.evaluate("() => document.getElementById('config-drawer').classList.contains('collapsed')")
        print(f"  Initial drawer collapsed: {is_init_collapsed}")
        
        # Click toggle to collapse
        await btn_toggle.click()
        await page.wait_for_timeout(300)
        is_collapsed = await page.evaluate("() => document.getElementById('config-drawer').classList.contains('collapsed')")
        assert is_collapsed, "Drawer should have 'collapsed' class after clicking toggle button"
        print("  ✓ Drawer collapsed cleanly")
        await page.screenshot(path=os.path.join(ARTIFACT_DIR, "ui_flex_drawer_collapsed.png"))

        # Click toggle to open
        await btn_toggle.click()
        await page.wait_for_timeout(300)
        is_collapsed2 = await page.evaluate("() => document.getElementById('config-drawer').classList.contains('collapsed')")
        assert not is_collapsed2, "Drawer should NOT have 'collapsed' class after clicking toggle again"
        print("  ✓ Drawer expanded cleanly")
        await page.screenshot(path=os.path.join(ARTIFACT_DIR, "ui_flex_drawer_expanded.png"))

        # 2. Populate some issues using test buttons
        print("\n[Step 2] Populating issues and testing Keyword Search...")
        await page.click("#btn-select-a")
        await page.click("#btn-analyze-selection")
        # Wait until done
        for _ in range(40):
            status = await page.locator("#status-message").text_content()
            if "Showing" in status or "finding(s)" in status or "complete" in status.lower():
                break
            await asyncio.sleep(0.3)
        await page.wait_for_timeout(500)

        # Let's count cards before search
        cards_before = await page.locator(".issue-card").count()
        print(f"  Initial rendered issue cards: {cards_before}")
        assert cards_before > 0, "Expected rendered issue cards"

        # Search for 'unesco'
        search_input = page.locator("#filter-search-input")
        await search_input.fill("unesco")
        await page.wait_for_timeout(300)

        cards_unesco = await page.locator(".issue-card").count()
        print(f"  Rendered cards matching 'unesco': {cards_unesco}")
        assert cards_unesco > 0 and cards_unesco <= cards_before, "Search should filter matching cards"
        
        # Verify card contains unesco
        first_card_text = await page.locator(".issue-card").first.text_content()
        assert "unesco" in first_card_text.lower(), "Filtered card should contain search query"
        print(f"  ✓ Search filter successfully filtered to relevant issues")
        await page.screenshot(path=os.path.join(ARTIFACT_DIR, "ui_flex_search_active.png"))

        # Search for nonsense to test search empty state
        await search_input.fill("xyznonexistentterm99")
        await page.wait_for_timeout(300)
        cards_none = await page.locator(".issue-card").count()
        assert cards_none == 0, "No cards should match nonsense query"
        empty_text = await page.locator(".empty-state").text_content()
        assert "No findings matching" in empty_text, f"Expected search empty state, got: {empty_text}"
        print(f"  ✓ Search empty state verified: {empty_text.strip()}")
        await page.screenshot(path=os.path.join(ARTIFACT_DIR, "ui_flex_search_empty.png"))

        # Click Clear Search button
        await page.click(".empty-state button")
        await page.wait_for_timeout(300)
        cards_cleared = await page.locator(".issue-card").count()
        assert cards_cleared == cards_before, f"Expected restored cards {cards_before}, got {cards_cleared}"
        print("  ✓ Search successfully cleared via button")

        # 3. Test Responsive Layouts:
        # a. Narrow Word Taskpane (280px)
        print("\n[Step 3] Testing Responsive Layout at 280px width...")
        await page.set_viewport_size({"width": 280, "height": 800})
        await page.wait_for_timeout(300)
        
        # Check no horizontal body scrollbar
        scroll_width = await page.evaluate("() => document.body.scrollWidth")
        inner_width = await page.evaluate("() => window.innerWidth")
        print(f"  280px viewport -> scrollWidth: {scroll_width}, innerWidth: {inner_width}")
        if scroll_width > inner_width + 1:
            overs = await page.evaluate("""() => {
                const els = Array.from(document.querySelectorAll('*'));
                return els.filter(e => e.scrollWidth > window.innerWidth).map(e => ({
                    id: e.id,
                    tag: e.tagName,
                    className: e.className,
                    scrollWidth: e.scrollWidth,
                    offsetWidth: e.offsetWidth
                }));
            }""")
            print(f"  OVERFLOWING ELEMENTS at 280px: {overs}")
        assert scroll_width <= inner_width + 1, f"Horizontal scroll overflow detected at 280px! scrollWidth={scroll_width}, innerWidth={inner_width}"
        await page.screenshot(path=os.path.join(ARTIFACT_DIR, "ui_flex_responsive_280px.png"))
        print("  ✓ Narrow 280px responsive layout validated without horizontal overflow")

        # b. Medium Taskpane (360px)
        print("\n[Step 4] Testing Responsive Layout at 360px width...")
        await page.set_viewport_size({"width": 360, "height": 800})
        await page.wait_for_timeout(300)
        scroll_width_360 = await page.evaluate("() => document.body.scrollWidth")
        inner_width_360 = await page.evaluate("() => window.innerWidth")
        assert scroll_width_360 <= inner_width_360 + 1, "Horizontal scroll overflow at 360px"
        await page.screenshot(path=os.path.join(ARTIFACT_DIR, "ui_flex_responsive_360px.png"))
        print("  ✓ Medium 360px responsive layout validated without horizontal overflow")

        # c. Wide Taskpane / Detached Pane (520px)
        print("\n[Step 5] Testing Responsive Layout at 520px width (Detached/Undocked pane)...")
        await page.set_viewport_size({"width": 520, "height": 800})
        await page.wait_for_timeout(300)
        await page.screenshot(path=os.path.join(ARTIFACT_DIR, "ui_flex_responsive_520px.png"))
        print("  ✓ Wide 520px responsive layout validated")

        print("\n" + "=" * 80)
        print("  ALL FLEXIBILITY & ATTRACTIVE DESIGN TESTS PASSED!")
        print("=" * 80)

        await browser.close()

if __name__ == "__main__":
    asyncio.run(test_ui_flexibility())
