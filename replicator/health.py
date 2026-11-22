"""Check that a captured site really works offline, and fix what can be fixed."""
from __future__ import annotations

import ipaddress
import json
import re
import time
from urllib.parse import urlsplit

from .server import ReplayServer
from .store import Archive
from .util import CHROMIUM_ARGS, path_query

OPTIONAL = ("google-analytics", "googletagmanager", "doubleclick", "facebook.net", "facebook.com/tr", "hotjar",
            "segment.io", "sentry", "clarity.ms", "plausible", "vercel-insights", "vitals.vercel",
            "_vercel/insights", "/cdn-cgi/", "/favicon.ico")
FLIGHT_GAP = re.compile(rb'(?<!\\n)(?<=[\]}])"\]\)</script><script>self\.__next_f\.push\(\[1,"'
                        rb'(?=[0-9a-f]+:(?:[A-Z]?\[|\\"|\{|null))')
SKIP_HEADERS = {"content-encoding", "content-length", "transfer-encoding", "connection"}


def _html_urls(conn) -> list[str]:
    return [r["url"] for r in conn.execute(
        "SELECT url FROM responses WHERE method='GET' AND status=200 AND lower(mime) LIKE '%html%' ORDER BY id")]


def find_page_damage(archive: Archive) -> list[str]:
    """Pages whose embedded Next.js data lost a line break, which stops the whole app from starting."""
    conn = archive.connect()
    try:
        return [u for u in _html_urls(conn) if FLIGHT_GAP.search(archive.read_entry_bytes(u, conn))]
    finally:
        conn.close()


def repair_pages(archive: Archive, log=print) -> int:
    fixed = 0
    conn = archive.connect()
    try:
        for url in _html_urls(conn):
            body = archive.read_entry_bytes(url, conn)
            new, n = FLIGHT_GAP.subn(lambda m: b"\\n" + m.group(0), body)
            if n:
                archive.save_entry_bytes(url, new, conn)
                fixed += n
                log(f"Repaired {n} damaged spot(s) in {url}")
    finally:
        conn.close()
    return fixed


def check_site(archive: Archive, log=print, max_pages: int = 4, wait: float = 6.0) -> dict:
    from playwright.sync_api import sync_playwright

    server = ReplayServer(archive, log=lambda *_: None)
    server.start()
    errors: list[str] = []
    objects = 0
    conn = archive.connect()
    pages = _html_urls(conn)
    conn.close()
    start = server.start_url
    others = [u for u in pages if u != start and u.startswith(server.primary_origin)][:max(0, max_pages - 1)]
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=CHROMIUM_ARGS)
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.on("pageerror", lambda e: errors.append(str(e).split("\n", 1)[0][:200]))
            page.goto(server.launch_url, timeout=60000)
            page.wait_for_function("!location.pathname.startsWith('/__boot')", timeout=30000)
            page.wait_for_timeout(int(wait * 1000))
            objects = page.evaluate("window.__replicator_control ? window.__replicator_control.tree().length : 0")
            for url in others:
                log(f"Checking {url}")
                page.goto(server.base_url + path_query(url), timeout=60000)
                page.wait_for_timeout(2500)
            browser.close()
    finally:
        server.stop()
    missing, optional, too_big = [], [], []
    for line in dict.fromkeys(server.misses):
        m = re.fullmatch(r"(\S+) (\S+)(?: \((.*)\))?", line)
        if not m or m[3] == "page not captured":
            continue
        if m[3]:
            too_big.append(m[2])
        elif any(x in m[2].lower() for x in OPTIONAL) or m[1] != "GET":
            optional.append(m[2])
        else:
            missing.append(m[2])
    errors = list(dict.fromkeys(errors))
    # React repairs these by itself. They appear when text in an edited page differs from its data.
    notes = [e for e in errors if re.search(r"Minified React error #(418|423|425)\b", e)]
    errors = [e for e in errors if e not in notes]
    damaged = find_page_damage(archive) if any("JSON" in e for e in errors) else []
    result = {"checked_at": time.time(), "pages": 1 + len(others), "errors": errors, "notes": notes, "missing": missing,
              "optional": optional, "too_big": too_big, "objects_3d": objects, "damaged": damaged,
              "ok": not errors and not missing and not too_big}
    (archive.dir / "health.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    return result


def summary(r: dict) -> str:
    if r["ok"]:
        return f"Check passed: {r['pages']} page(s) work offline, nothing is missing."
    parts = []
    if r["missing"]:
        parts.append(f"{len(r['missing'])} missing file(s)")
    if r["too_big"]:
        parts.append(f"{len(r['too_big'])} file(s) over the size limit")
    if r["errors"]:
        parts.append(f"{len(r['errors'])} page error(s)")
    return "Check found problems: " + ", ".join(parts) + "."


def _public_http(url: str, allow_private: bool) -> bool:
    s = urlsplit(url)
    if s.scheme not in ("http", "https") or not s.hostname:
        return False
    if allow_private:
        return True
    if s.hostname == "localhost" or s.hostname.endswith((".localhost", ".local")):
        return False
    try:
        return ipaddress.ip_address(s.hostname).is_global
    except ValueError:
        return True


def fetch_missing(archive: Archive, urls: list[str], log=print, allow_private: bool = False) -> int:
    """Download files the offline copy asked for but does not have."""
    from playwright.sync_api import sync_playwright

    saved = 0
    conn = archive.connect()
    try:
        with sync_playwright() as p:
            web = p.request.new_context(ignore_https_errors=True)
            for url in urls:
                if not _public_http(url, allow_private):
                    log(f"  skipped {url}")
                    continue
                try:
                    r = web.get(url, timeout=30000)
                    if r.status != 200:
                        log(f"  could not get {url} (status {r.status})")
                        continue
                    headers = [[h["name"], h["value"]] for h in r.headers_array if h["name"].lower() not in SKIP_HEADERS]
                    archive.put(conn, method="GET", url=url, status=200, status_text="OK", req_headers=[],
                                resp_headers=headers, body=r.body(), resource_type="fetch")
                    saved += 1
                except Exception as e:
                    log(f"  could not get {url}: {str(e)[:120]}")
            web.dispose()
    finally:
        conn.close()
    log(f"Saved {saved} of {len(urls)} missing file(s).")
    return saved
