"""Re-fetch the frozen job-postings snapshot (offline maintenance; needs network).

    python -m scripts.refresh_snapshot [--role ROLE] [--force]
Uses the JobSpy provider with the same request size as the Market Demand Agent (limit=50).
Refuses to write a file with fewer than 10 postings.
"""
import argparse
import json
import re
import sys
import time

from app.config import get_settings

MIN_POSTINGS = 10
ROLES = ["Cybersecurity Analyst", "Data Engineer", "Full-Stack Developer",
         "Data Scientist", "ML Engineer", "DevOps Engineer"]


def slug(role: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", role.lower()).strip("-")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", choices=ROLES)
    ap.add_argument("--force", action="store_true", help="overwrite existing files")
    args = ap.parse_args(argv)

    from app.providers.jobspy_provider import JobSpyProvider
    provider = JobSpyProvider()
    out_dir = get_settings().snapshot_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    status = 0
    for role in [args.role] if args.role else ROLES:
        path = out_dir / f"{slug(role)}.json"
        if path.exists() and not args.force:
            print(f"{role}: snapshot exists, skipping (use --force)")
            continue
        postings = []
        for attempt in range(3):
            postings = provider.fetch(role, limit=50)
            if len(postings) >= MIN_POSTINGS:
                break
            print(f"{role}: only {len(postings)} postings, retrying ({attempt + 1}/3)")
            time.sleep(10)
        if len(postings) < MIN_POSTINGS:
            print(f"{role}: only {len(postings)} postings, refusing to write {path.name}")
            status = 1
            continue
        with_desc = sum(1 for x in postings if len(x["description"]) > 200)
        path.write_text(json.dumps({
            "role": role, "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"), "request_limit": 50,
            "n_postings": len(postings), "n_with_description": with_desc,
            "sites": ["indeed", "google", "zip_recruiter"], "hours_old": 24 * 30,
            "postings": postings,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{role}: {len(postings)} postings saved ({with_desc} with a description)")
    return status


if __name__ == "__main__":
    sys.exit(main())
