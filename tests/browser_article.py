"""Read/export an existing article job; MDE_TEST_URL and MDE_TEST_ARTICLE identify test data."""

import os

from playwright.sync_api import expect, sync_playwright


def main():
    base = os.environ["MDE_TEST_URL"]
    job_id = os.environ["MDE_TEST_ARTICLE"]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base)
        doc = page.request.get(f"{base}/api/jobs/{job_id}/document").json()["document"]
        assert doc["body_markdown"]
        page.locator(".job-select").filter(has=page.get_by_text(doc["title"], exact=True)).click()
        expect(page.locator(".document-body h1")).to_have_text(doc["title"])
        assert page.locator("#export-format option[value=srt]").is_disabled()
        assert "0:00" not in page.locator("#reader-status").inner_text()
        assert page.locator(".document-body script, .document-body iframe").count() == 0
        images = page.locator(".document-body img")
        assert images.count() == doc["body_markdown"].count("data:image/")
        for image in images.all():
            image.scroll_into_view_if_needed()
            expect(image).to_be_visible()
            page.wait_for_function("(img)=>img.complete && img.naturalWidth>0", arg=image.element_handle())
        for fmt in ("md", "json"):
            page.locator("#export-format").select_option(fmt)
            with page.expect_download() as download:
                page.locator("#download-button").click()
            assert download.value.suggested_filename.endswith("." + fmt)
        page.locator("#raw-view").click()
        assert "data:image/" in page.locator(".document-body.raw").inner_text()
        page.locator("#read-view").click()
        page.locator("#reader-content").evaluate("(node)=>node.scrollTop=0")
        screen = os.environ.get("MDE_TEST_SCREENSHOT")
        if screen:
            page.screenshot(path=screen + "-desktop.png")
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator(".document-body h1").scroll_into_view_if_needed()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if screen:
            page.screenshot(path=screen + "-mobile.png")
        assert not errors, errors
        browser.close()
    print(
        "Article browser passed: images decoded, article status, MD/JSON, no SRT, desktop/390px, no script errors."
    )


if __name__ == "__main__":
    main()
