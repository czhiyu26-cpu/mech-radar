"""Build static GitHub Pages bundle + sanitized snapshot.json for MechRadar.

Usage:
    python build_site.py             # Export current SQLite DB -> data/snapshot.json & dist/
    python build_site.py --crawl     # Crawl live sources (merging into baseline), then export dist/
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
from datetime import datetime
from typing import Any, Dict, List

import analyzer
import crawler
import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
SNAPSHOT_PATH = os.path.join(DATA_DIR, "snapshot.json")
STATIC_DIR = os.path.join(BASE_DIR, "static")
DIST_DIR = os.path.join(BASE_DIR, "dist")


def _load_existing_snapshot() -> Dict[str, Any]:
    if not os.path.isfile(SNAPSHOT_PATH):
        return {}
    try:
        with open(SNAPSHOT_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _seed_db_from_snapshot_if_needed() -> None:
    """In CI/fresh runners where mech_radar.db doesn't exist yet, seed from baseline snapshot."""
    db.init_db()
    existing_snap = _load_existing_snapshot()
    snap_jobs = existing_snap.get("jobs") or []
    if not snap_jobs:
        return
    with db.get_conn() as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    if cnt > 0:
        return

    rebuilt: List[Dict[str, Any]] = []
    for j in snap_jobs:
        if j.get("source") == "manual":
            continue
        rec = analyzer.enrich_job(
            {
                "source": j.get("source") or "iguopin",
                "source_label": j.get("source_label") or "",
                "external_id": j.get("id") or "",
                "title": j.get("title") or "",
                "company": j.get("company") or "",
                "company_type": j.get("company_type") or "",
                "location": " ".join(j.get("locations") or [j.get("city") or ""]),
                "role_track": j.get("role_track") or "",
                "recruit_type": j.get("recruit_type") or "全职",
                "salary_text": j.get("salary_text") or "面议",
                "min_wage": j.get("salary_min_k") if (j.get("salary_min_k") or -1) > 0 else 0,
                "max_wage": j.get("salary_max_k") if (j.get("salary_max_k") or -1) > 0 else 0,
                "is_negotiable": (j.get("salary_min_k") or -1) < 0,
                "education": j.get("education") or "未注明",
                "description": j.get("description") or "",
                "apply_url": j.get("apply_url") or "",
                "published_at": j.get("published_at") or "",
                "deadline_at": j.get("deadline_at") or "",
            }
        )
        # Preserve original ID and extra source_details so existing links stay stable
        rec["id"] = j.get("id") or rec["id"]
        details = {
            "locations": analyzer.clean_locations(j.get("locations") or []) or [rec["city"]],
            "experience": j.get("experience") or "",
        }
        if j.get("directory_only") and j.get("company") in ("汇川技术", "迈瑞医疗"):
            details["directory_only"] = True
        rec["source_details"] = details
        rebuilt.append(rec)

    if rebuilt:
        db.upsert_jobs(rebuilt, mark_new=False)


def export_snapshot(repo_url: str = "") -> Dict[str, Any]:
    db.init_db()
    data = db.query_jobs({"include_archived": "1", "sort": "match"})

    # Strip any private user tracking/notes and manual entries before exporting public JSON
    public_jobs: List[Dict[str, Any]] = []
    for j in data["jobs"]:
        if j.get("source") == "manual":
            continue
        clean_job = dict(j)
        clean_job["app_status"] = "inbox"
        clean_job["user_note"] = ""
        clean_job["updated_at"] = clean_job.get("published_at") or ""
        public_jobs.append(clean_job)

    snapshot = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "repo_url": repo_url or "https://github.com/czhiyu26-cpu/mech-radar",
        "jobs": public_jobs,
        "cities": data["cities"],
        "stats": {
            **data["stats"],
            "saved": 0,
            "applied": 0,
            "interviewing": 0,
            "offers": 0,
        },
        "last_run": data["last_run"],
        "crawl_history": data["crawl_history"],
    }

    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, separators=(",", ":"))

    return snapshot


def build_dist(snapshot: Dict[str, Any]) -> None:
    if os.path.isdir(DIST_DIR):
        shutil.rmtree(DIST_DIR)
    os.makedirs(DIST_DIR, exist_ok=True)

    # Copy index.html to root of dist/
    shutil.copy2(os.path.join(STATIC_DIR, "index.html"), os.path.join(DIST_DIR, "index.html"))

    # Copy static assets to dist/static/
    dist_static = os.path.join(DIST_DIR, "static")
    shutil.copytree(STATIC_DIR, dist_static)

    # Write snapshot into dist/data/snapshot.json
    dist_data = os.path.join(DIST_DIR, "data")
    os.makedirs(dist_data, exist_ok=True)
    with open(os.path.join(dist_data, "snapshot.json"), "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, separators=(",", ":"))

    # Disable Jekyll processing on GitHub Pages
    with open(os.path.join(DIST_DIR, ".nojekyll"), "w", encoding="utf-8") as f:
        f.write("")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build MechRadar static site + snapshot")
    parser.add_argument("--crawl", action="store_true", help="Run live crawlers before exporting")
    parser.add_argument("--full", action="store_true", help="Use full keyword crawl mode")
    parser.add_argument("--repo-url", default="", help="GitHub repository URL")
    args = parser.parse_args()

    _seed_db_from_snapshot_if_needed()

    if args.crawl:
        try:
            res = crawler.run_all_crawlers(progress_cb=print, full_mode=args.full)
            print("Crawl summary:", json.dumps(res, ensure_ascii=False))
        except Exception as exc:
            print(f"Warning: crawl partially failed ({exc}); keeping baseline snapshot data.")

    snapshot = export_snapshot(repo_url=args.repo_url)
    build_dist(snapshot)
    print(f"Built dist/ with {len(snapshot['jobs'])} public jobs -> {DIST_DIR}")


if __name__ == "__main__":
    main()
