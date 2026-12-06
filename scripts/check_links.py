#!/usr/bin/env python3
"""Check that the links in every skill's references/sources.md still answer.

Maintenance tooling for this repository, not part of any skill: it makes
network requests, which bundled skill scripts never do. Run weekly in CI.

Exit codes: 0 every link answered, 1 at least one link is dead, 2 no links found.
A 401, 403 or 429 counts as "answered": the page exists but refuses robots.
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\]\((https?://[^)\s]+)\)")
ALIVE = {401, 403, 405, 429}
AGENT = "egecan-skills-link-check/1.0"


def collect(root):
    found = {}
    for path in sorted(root.glob("skills/*/references/*.md")):
        for url in LINK.findall(path.read_text(encoding="utf-8")):
            found.setdefault(url.split("#")[0], set()).add(str(path.relative_to(root)))
    return found


def probe(url, timeout):
    last = "no attempt"
    for method in ("HEAD", "GET"):
        request = urllib.request.Request(url, method=method, headers={"User-Agent": AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return True, str(response.status)
        except urllib.error.HTTPError as error:
            if error.code in ALIVE:
                return True, str(error.code)
            last = str(error.code)
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last = type(error).__name__
    return False, last


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--timeout", type=float, default=20.0, help="seconds per request")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    links = collect(ROOT)
    if not links:
        print(json.dumps({"error": "no links found"}, indent=2))
        return 2
    urls = sorted(links)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(lambda url: probe(url, args.timeout), urls))
    dead = [{"url": url, "result": detail, "listed_in": sorted(links[url])}
            for url, (ok, detail) in zip(urls, results) if not ok]
    print(json.dumps({"checked": len(urls), "dead": dead}, indent=2))
    return 1 if dead else 0


if __name__ == "__main__":
    sys.exit(main())
