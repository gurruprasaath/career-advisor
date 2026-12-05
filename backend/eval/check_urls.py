"""Check whether the resource URLs recommended by each condition actually exist.

YouTube watch URLs are checked with the oEmbed endpoint (a deleted or invented video id returns 404; 200 and 401
both mean the video exists). Other URLs get an HTTP request: 2xx/3xx = resolves, 401/403/429/999 = blocked
(the site refuses automated requests, so existence is unknown), anything else or a network failure = dead.

    .venv\\Scripts\\python.exe -m eval.check_urls
"""
import json
import re
import time
from urllib.parse import quote

import httpx

from .common import RESULTS, read_jsonl

STATUS_FILE = RESULTS / "url_status.json"
status = json.loads(STATUS_FILE.read_text(encoding="utf-8")) if STATUS_FILE.exists() else {}

urls = set()
for f in RESULTS.glob("matrix_*.jsonl"):
    for r in read_jsonl(f):
        urls.update(u for u in r.get("metrics", {}).get("urls", []) if u)
todo = sorted(u for u in urls if u not in status)
print(f"{len(urls)} distinct URLs, {len(todo)} to check")

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
YT = re.compile(r"(youtube\.com/watch|youtu\.be/)")


def check(client, url):
    try:
        if YT.search(url):
            r = client.get("https://www.youtube.com/oembed?format=json&url=" + quote(url, safe=""), timeout=15)
            if r.status_code in (200, 401):
                return "exists"
            return "dead" if r.status_code in (400, 404) else f"unknown-{r.status_code}"
        r = client.get(url, headers=UA, timeout=15, follow_redirects=True)
        if r.status_code < 400:
            return "resolves"
        if r.status_code in (401, 403, 429, 999):
            return "blocked"
        return "dead"
    except (httpx.InvalidURL, httpx.UnsupportedProtocol):
        return "dead"
    except Exception:
        return "dead"


with httpx.Client() as client:
    for k, u in enumerate(todo, 1):
        status[u] = check(client, u)
        if k % 25 == 0:
            STATUS_FILE.write_text(json.dumps(status, indent=1), encoding="utf-8")
            print(k, "/", len(todo), flush=True)
        time.sleep(0.2)
STATUS_FILE.write_text(json.dumps(status, indent=1), encoding="utf-8")
from collections import Counter
print(Counter(status.values()))
