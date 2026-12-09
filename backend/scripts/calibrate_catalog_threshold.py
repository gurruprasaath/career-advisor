"""Tune the catalog's skill-mapping threshold and margin (needs network once; then cached).

    python -m scripts.calibrate_catalog_threshold

Applies the full live rule (best skill + threshold + margin) to
- positives: the 120 hand-made seed courses (title + their page's meta description), which must
  map to their own skill;
- negatives: NPTEL courses from non-computing disciplines (aerospace, biotech, chemical,
  chemistry, civil, mechanical, metallurgy, mining, ocean), which must map to no skill.
  (Microsoft Learn modules for off-taxonomy products were tried first and rejected as
  negatives: many do teach a listed skill, e.g. "Web accessibility principles" or Copilot
  agent modules, and the live refresh skips those products anyway.)
Picks the pair with the highest seed recall whose false links stay <= 5% of all assignments.
Copy the printed values into CATALOG_THRESHOLD / CATALOG_MARGIN (config.py defaults).
"""
import html
import json
import re
import sys

import httpx
import numpy as np

from app.config import BACKEND_DIR
from app.core import catalog
from app.core.catalog_refresh import UA, Mapper, candidate_text, parse_nptel

CACHE = BACKEND_DIR / "eval" / "data" / "catalog_calibration_texts.json"
OUT = BACKEND_DIR / "eval" / "results" / "catalog_calibration.json"
MAX_FALSE_LINK_RATE = 0.05
N_NEGATIVES = 300
NON_COMPUTING = {"101", "102", "103", "104", "105", "112", "113", "114", "116"}  # NPTEL discipline codes
META = re.compile(r'<meta[^>]+(?:name|property)="(?:og:)?description"[^>]+content="([^"]*)"', re.I)


def texts() -> dict:
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))
    seeds = catalog.read(catalog.SEED)
    pos = []
    with httpx.Client(headers=UA, follow_redirects=True, timeout=15) as c:
        for s in seeds:
            try:
                m = META.search(c.get(s["url"]).text[:200000])
                desc = html.unescape(m.group(1)) if m else ""
            except httpx.HTTPError:
                desc = ""
            pos.append({"id": s["id"], "skill_id": s["skill_id"], "text": candidate_text(s["title"], desc)})
        neg = sorted(parse_nptel(c.get("https://nptel.ac.in/courses").text, NON_COMPUTING), key=lambda r: r["id"])
    step = max(1, len(neg) // N_NEGATIVES)
    data = {"positives": pos, "negatives": [{"id": r["id"], "text": r["text"]} for r in neg[::step][:N_NEGATIVES]]}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return data


def main() -> int:
    data = texts()
    m = Mapper()
    pos_rows = m.scores([p["text"] for p in data["positives"]])
    neg_rows = m.scores([n["text"] for n in data["negatives"]])
    best = None
    grid = []
    for t in np.arange(0.20, 0.81, 0.01):
        for mg in (0.0, 0.02, 0.04, 0.06, 0.08, 0.10):
            picks = [m.pick(r, threshold=t, margin=mg)[0] for r in pos_rows]
            right = sum(p == s["skill_id"] for p, s in zip(picks, data["positives"]))
            wrong = sum(p is not None and p != s["skill_id"] for p, s in zip(picks, data["positives"]))
            neg = sum(m.pick(r, threshold=t, margin=mg)[0] is not None for r in neg_rows)
            assigned = right + wrong + neg
            rate = (wrong + neg) / assigned if assigned else 0.0
            row = {"threshold": round(float(t), 2), "margin": mg, "recall": right / len(picks),
                   "false_link_rate": rate, "seed_wrong": wrong, "negatives_linked": neg}
            grid.append(row)
            if rate <= MAX_FALSE_LINK_RATE and (best is None or row["recall"] > best["recall"]):
                best = row
    if best is None:
        print("no threshold reaches a 5% false-link rate")
        return 1
    OUT.write_text(json.dumps({"chosen": best, "n_positives": len(pos_rows), "n_negatives": len(neg_rows),
                               "grid": grid}, indent=1), encoding="utf-8")
    print(json.dumps(best))
    return 0


if __name__ == "__main__":
    sys.exit(main())
