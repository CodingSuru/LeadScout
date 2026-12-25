# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Optional: render JavaScript-heavy pages in a real browser and read them (DOM + screenshot OCR).
Needs:  pip install playwright rapidocr-onnxruntime pillow   then   playwright install chromium
This is the practical slice of the PixelRAG idea ('read the page the way a person sees it')."""
import threading

from . import crawl

_lock = threading.Lock()


def available():
    try:
        import playwright.sync_api  # noqa
        return True
    except Exception:
        return False


def render(urls, screenshot=True):
    """Return [(url, html, png_bytes_or_None)] for the urls that loaded. Never raises."""
    out = []
    with _lock:
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.route("**/*", lambda route: route.continue_() if crawl.public_url(route.request.url) else route.abort())
                for u in urls:
                    try:
                        if not crawl.public_url(u) or not crawl.allowed(u):
                            continue
                        page.goto(u, wait_until="networkidle", timeout=20000)
                        html = page.content()
                        png = page.screenshot(full_page=True) if screenshot else None
                        out.append((u, html, png))
                    except Exception:
                        continue
                browser.close()
        except Exception:
            pass
    return out
