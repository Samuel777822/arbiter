"""Walk every public page of a running Arbiter at a phone width and a desktop width, and report problems: pages that
fail, links that go nowhere, anything wider than the screen, images that don't load, and errors in the browser console.

    python tools/check_site.py https://arbiter.agentdaemon.xyz        (uses Microsoft Edge through Playwright)"""
from __future__ import annotations

import sys
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import sync_playwright

START = ["/", "/how-it-works", "/pricing", "/about", "/contact", "/contact?topic=host", "/faq", "/privacy", "/terms",
         "/demo", "/login"]
SIZES = {"phone": {"width": 375, "height": 812}, "desktop": {"width": 1366, "height": 800}}
OVERFLOW_JS = """() => {
  const W = document.documentElement.clientWidth, out = [];
  if (document.documentElement.scrollWidth > W + 1) out.push('page is ' + document.documentElement.scrollWidth + 'px wide');
  document.querySelectorAll('main *, header *, footer *').forEach(e => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (r.width && r.right > W + 1 && s.position !== 'fixed' && s.position !== 'absolute' && !e.closest('.page-art, details:not([open])'))
      out.push(e.tagName.toLowerCase() + '.' + (e.className || '') + ' ends at ' + Math.round(r.right));
  });
  const broken = [...document.images].filter(i => i.complete && i.naturalWidth === 0).map(i => 'broken image ' + i.src);
  return out.slice(0, 5).concat(broken);
}"""


def main(base: str) -> int:
    base = base.rstrip("/")
    host = urlsplit(base).netloc
    problems, links_seen = [], set()
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        for size_name, size in SIZES.items():
            ctx = browser.new_context(viewport=size)
            page = ctx.new_page()
            errors = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            for path in START:
                errors.clear()
                resp = page.goto(base + path, wait_until="load", timeout=90000)
                page.wait_for_timeout(400)
                status = resp.status if resp else 0
                if status != 200:
                    problems.append(f"[{size_name}] {path}: HTTP {status}")
                    continue
                for issue in page.evaluate(OVERFLOW_JS):
                    problems.append(f"[{size_name}] {path}: {issue}")
                for e in errors:
                    problems.append(f"[{size_name}] {path}: console: {e[:160]}")
                for href in page.eval_on_selector_all("a[href]", "els => els.map(e => e.getAttribute('href'))"):
                    url = urljoin(base + path, href)
                    if urlsplit(url).netloc == host and not href.startswith("#"):
                        links_seen.add(url.split("#")[0])
                for needed in ("site-head", "site-foot"):
                    if not page.locator(f".{needed}").count():
                        problems.append(f"[{size_name}] {path}: no .{needed}")
            ctx.close()
        api = p.request.new_context()
        for url in sorted(links_seen):
            r = api.get(url, max_redirects=0)
            if r.status >= 400:
                problems.append(f"link {url}: HTTP {r.status}")
        browser.close()
    print(f"Checked {len(START)} pages at {len(SIZES)} sizes and {len(links_seen)} links on {base}.")
    print("\n".join(problems) if problems else "No problems found.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8800"))
