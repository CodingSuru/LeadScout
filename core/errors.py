# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Central error recording. Every caught problem goes to (1) a ring buffer the page can show and (2) leadscout.log
next to the project, with the full traceback. Recording an error must never raise itself."""
import collections, functools, logging, logging.handlers, os, re, threading, time, traceback

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_PATH = os.environ.get("LEADSCOUT_LOG", os.path.join(BASE, "leadscout.log"))
_recent = collections.deque(maxlen=200)
_lock = threading.Lock()
listeners = []  # told about every problem (see report.py)
log = logging.getLogger("leadscout")
if not log.handlers:
    log.setLevel(logging.INFO)
    log.propagate = False
    try:
        _h = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(_h)
    except Exception:  # read-only folder etc.: keep running without a file
        log.addHandler(logging.NullHandler())


_SECRET = re.compile(r"((?:api_key|apikey|api|key|token)=)[^&\s'\"]+", re.I)


def redact(text):
    """API keys travel in some providers' URLs, and URLs end up in exception messages."""
    return _SECRET.sub(r"\1***", str(text))


def record(where, exc=None, detail=""):
    """Remember a problem. Safe to call from anywhere, including except-blocks."""
    try:
        text = redact(f"{type(exc).__name__}: {exc}" if exc is not None else detail)
        trace = redact("".join(traceback.format_exception(type(exc), exc, exc.__traceback__))) if exc is not None else ""
        with _lock:
            _recent.append({"time": time.strftime("%H:%M:%S"), "where": str(where)[:120], "error": text[:400], "trace": trace[-3000:]})
        log.error("%s | %s\n%s", where, text, trace)
        for fn in listeners:
            fn(str(where), exc, detail)
    except Exception:
        pass


def recent(n=50):
    with _lock:
        return list(_recent)[-n:][::-1]


def count():
    with _lock:
        return len(_recent)


def guard(where, default=None):
    """Decorator: a failure inside the function is recorded and `default` is returned instead of crashing."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **k):
            try:
                return fn(*a, **k)
            except Exception as e:
                record(where, e)
                return default
        return wrapper
    return deco
