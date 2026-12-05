"""Freeze live job postings so that every evaluation condition sees the same market.

    .venv\\Scripts\\python.exe -m eval.snapshot
Uses the production JobSpy provider with the same request size as the Market Demand Agent (limit=50).
"""
import json
import sys
import time

from .common import ROLES, configure, snapshot_path

configure("local")
from app.providers.jobspy_provider import JobSpyProvider  # noqa: E402

force = "--force" in sys.argv
provider = JobSpyProvider()
for role in ROLES:
    p = snapshot_path(role)
    if p.exists() and not force:
        print(f"{role}: snapshot exists, skipping")
        continue
    postings = []
    for attempt in range(3):
        postings = provider.fetch(role, limit=50)
        if postings:
            break
        print(f"{role}: empty result, retrying ({attempt + 1}/3)")
        time.sleep(10)
    with_desc = sum(1 for x in postings if len(x["description"]) > 200)
    p.write_text(json.dumps({
        "role": role, "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"), "request_limit": 50,
        "n_postings": len(postings), "n_with_description": with_desc,
        "sites": ["indeed", "google", "zip_recruiter"], "hours_old": 24 * 30,
        "postings": postings,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{role}: {len(postings)} postings saved ({with_desc} with a description)")
