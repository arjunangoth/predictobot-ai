"""Optional real-browser smoke test; pip install playwright and install Chromium."""
import os
import threading
import time

import httpx
import uvicorn
from playwright.sync_api import sync_playwright

from chatbot.server import Config, create_app


def mock_model(request):
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=(
        'data: {"choices":[{"delta":{"content":"Test reply."},"finish_reason":"stop"}]}\n\n'
        'data: [DONE]\n\n'
    ))


def main():
    app = create_app(Config(), httpx.MockTransport(mock_model))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=18765, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        assert server.started, "Server did not start"
        with sync_playwright() as p:
            launch = {"headless": True}
            if os.getenv("CHROMIUM_PATH"):
                launch["executable_path"] = os.environ["CHROMIUM_PATH"]
            browser = p.chromium.launch(**launch)
            page = browser.new_page(viewport={"width": 1280, "height": 800}, accept_downloads=True)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto("http://127.0.0.1:18765/")
            page.wait_for_function("document.querySelector('#model').textContent.includes('qwen3:4b')")
            page.locator("#prompt").fill("First message")
            page.locator("#send").click()
            page.locator(".assistant .bubble").get_by_text("Test reply.", exact=True).wait_for()
            page.locator("#retry").wait_for()
            page.locator("#prompt").fill("Second message")
            page.locator("#send").click()
            page.wait_for_function("document.querySelectorAll('.assistant .bubble').length===2 && !document.querySelector('#send').disabled")
            page.reload()
            assert page.locator(".assistant .bubble").count() == 2
            with page.expect_download() as info:
                page.locator("#export").click()
            assert info.value.suggested_filename == "predicto-chat.json"
            page.locator("#retry").click()
            page.wait_for_function("!document.querySelector('#send').disabled")
            assert page.locator(".assistant .bubble").count() == 2
            page.locator("#theme").click()
            assert page.locator("html").get_attribute("data-theme") == "light"
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator("#menu").click()
            assert "open" in page.locator("#sidebar").get_attribute("class")
            page.locator("#save").uncheck()
            assert page.evaluate("localStorage.getItem('predicto.chat.v1')") is None
            page.on("dialog", lambda d: d.accept())
            page.locator("#clear").click()
            assert page.locator(".message").count() == 0
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not errors, errors
            if os.getenv("SCREENSHOT_PATH"):
                page.keyboard.press("Escape")
                page.screenshot(path=os.environ["SCREENSHOT_PATH"])
            browser.close()
        print("Browser smoke test passed (desktop, mobile, streaming, history, regeneration, export, theme, clear).")
    finally:
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
