# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
import threading, time
import requests

REGION = {"IN": "in-en", "US": "us-en", "GB": "uk-en", "DE": "de-en", "CA": "ca-en", "AU": "au-en"}
_lock, _last = threading.Lock(), [0.0]


def _throttle(gap=2.0):
    with _lock:
        wait = _last[0] + gap - time.time()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()


def run_query_full(q, n=10, searx_url=None, region_code="IN", backend=None):
    """Return [{url,title,body}]. Throttled so parallel workers do not hammer the engine."""
    _throttle()
    if searx_url:
        r = requests.get(searx_url.rstrip("/") + "/search", params={"q": q, "format": "json"}, timeout=25,
                         headers={"User-Agent": "LeadScout/3.0"})
        r.raise_for_status()
        return [{"url": x.get("url"), "title": x.get("title", ""), "body": x.get("content", "")}
                for x in r.json().get("results", [])][:n]
    try:
        from ddgs import DDGS
    except ImportError:
        from duckduckgo_search import DDGS
    with DDGS() as d:
        kw = dict(region=REGION.get(region_code, "wt-wt"), max_results=n)
        if backend:
            kw["backend"] = backend  # one engine: duckduckgo, yahoo, brave, mojeek, startpage or google
        try:
            res = d.text(q, **kw)
        except TypeError:
            res = d.text(q, max_results=n)
    return [{"url": x.get("href") or x.get("url"), "title": x.get("title", ""), "body": x.get("body", "")} for x in res]


def run_query(q, n=10, searx_url=None, region_code="IN", backend=None):
    return [r["url"] for r in run_query_full(q, n, searx_url, region_code, backend) if r["url"]]
