import os
import sys
import asyncio
from playwright.async_api import async_playwright

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

ARTIFACT_DIR = r"C:\Users\MuthuSneka\.gemini\antigravity-ide\brain\b843fd67-3615-498e-b4f6-f935d0810969"

async def test_shrinked_status_filters():
    print("=" * 80)
    print("  VERIFYING STATUS FILTERS FLEXIBILITY WHEN SHRINKED")
    print("=" * 80)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--ignore-certificate-errors"])
        
        # Test 1: Shrinked viewport width 280px (Narrow Word Taskpane)
        print("\n[Step 1] Testing Shrinked Viewport at 280px...")
        context = await browser.new_context(ignore_https_errors=True, viewport={"width": 280, "height": 800})
        page = await context.new_page()
        
        target_url = "https://localhost:3000/src/test_ui_harness.html"
        await page.goto(target_url, wait_until="networkidle")
        await page.wait_for_timeout(400)

        # Check all 6 pills are visible and within viewport bounds
        statuses = ["active", "pending", "review", "resolved", "dismissed", "all"]
        for stat in statuses:
            pill = page.locator(f"#status-pill-{stat}")
            assert await pill.is_visible(), f"Status pill #{stat} should be visible at 280px"
            box = await pill.bounding_box()
            assert box["x"] >= 0 and box["x"] + box["width"] <= 280 + 2, f"Pill #{stat} overflows horizontally: {box}"
            print(f"  ✓ Pill #{stat}: x={box['x']:.1f}, width={box['width']:.1f}, right={box['x']+box['width']:.1f} (Fully Visible)")

        # Verify no horizontal scrollbar
        sw = await page.evaluate("() => document.body.scrollWidth")
        iw = await page.evaluate("() => window.innerWidth")
        print(f"  ✓ 280px: scrollWidth={sw}, innerWidth={iw}")
        assert sw <= iw + 1, f"Horizontal overflow! scrollWidth={sw}, innerWidth={iw}"

        await page.screenshot(path=os.path.join(ARTIFACT_DIR, "status_filters_shrinked_280px.png"))
        print(f"  ✓ Saved screenshot: status_filters_shrinked_280px.png")

        # Test 2: Ultra-shrinked viewport width 250px
        print("\n[Step 2] Testing Ultra-Shrinked Viewport at 250px...")
        await page.set_viewport_size({"width": 250, "height": 800})
        await page.wait_for_timeout(300)
        
        for stat in statuses:
            pill = page.locator(f"#status-pill-{stat}")
            assert await pill.is_visible(), f"Status pill #{stat} should be visible at 250px"
            box = await pill.bounding_box()
            assert box["x"] >= 0 and box["x"] + box["width"] <= 250 + 2, f"Pill #{stat} overflows horizontally at 250px: {box}"
            print(f"  ✓ Pill #{stat} at 250px: x={box['x']:.1f}, width={box['width']:.1f} (Fully Visible)")

        sw_250 = await page.evaluate("() => document.body.scrollWidth")
        iw_250 = await page.evaluate("() => window.innerWidth")
        print(f"  ✓ 250px: scrollWidth={sw_250}, innerWidth={iw_250}")
        assert sw_250 <= iw_250 + 1, f"Horizontal overflow at 250px! scrollWidth={sw_250}, innerWidth={iw_250}"
        await page.screenshot(path=os.path.join(ARTIFACT_DIR, "status_filters_shrinked_250px.png"))
        print(f"  ✓ Saved screenshot: status_filters_shrinked_250px.png")

        # Test 3: Normal Word desktop width 320px
        print("\n[Step 3] Testing Standard Word Taskpane width at 320px...")
        await page.set_viewport_size({"width": 320, "height": 800})
        await page.wait_for_timeout(300)
        
        # Populate findings to test clicking each pill when shrinked
        await page.click("#btn-select-a")
        await page.click("#btn-analyze-selection")
        for _ in range(40):
            status = await page.locator("#status-message").text_content()
            if "complete" in status.lower() or "finding(s)" in status or "Showing" in status:
                break
            await asyncio.sleep(0.3)
        await page.wait_for_timeout(400)

        # Test clicking each status pill in shrinked mode
        print("\n[Step 4] Testing Clicking Status Pills when shrinked...")
        for stat in ["pending", "resolved", "dismissed", "all", "active"]:
            pill = page.locator(f"#status-pill-{stat}")
            await pill.click()
            await page.wait_for_timeout(250)
            is_active = await page.evaluate(f"() => document.getElementById('status-pill-{stat}').classList.contains('active')")
            assert is_active, f"Pill #{stat} should be active after click"
            status_text = await page.locator("#status-message").text_content()
            print(f"  ✓ Clicked status #{stat} -> Active: {is_active}, status message: '{status_text}'")

        await page.screenshot(path=os.path.join(ARTIFACT_DIR, "status_filters_shrinked_with_issues_320px.png"))
        print(f"  ✓ Saved screenshot: status_filters_shrinked_with_issues_320px.png")

        # Test 5: Wide viewport (500px)
        print("\n[Step 5] Testing Wide Viewport at 500px...")
        await page.set_viewport_size({"width": 500, "height": 800})
        await page.wait_for_timeout(300)
        await page.screenshot(path=os.path.join(ARTIFACT_DIR, "status_filters_wide_500px.png"))
        print(f"  ✓ Saved screenshot: status_filters_wide_500px.png")

        print("\n" + "=" * 80)
        print("  ALL SHRINKED STATUS FILTER TESTS PASSED COMPLETELY!")
        print("=" * 80)
        await browser.close()

if __name__ == "__main__":
    asyncio.run(test_shrinked_status_filters())
