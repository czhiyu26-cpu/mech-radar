"""SQLite persistence layer for MechRadar job aggregation & application tracker."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import analyzer
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mech_radar.db")

# Public metadata for pre-upgrade listings. Never overwrite application data.
SOURCE_INFO = json.loads(Path(__file__).with_name("source_metadata.json").read_text(encoding="utf-8"))
SOURCE_INFO.update({item["apply_url"]: item for item in SOURCE_INFO.values() if "apply_url" in item})

VALID_STATUSES = ("inbox", "saved", "applied", "assessment", "interview", "offer", "archived")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                dedup_key TEXT NOT NULL,
                source TEXT NOT NULL,
                source_label TEXT NOT NULL,
                title TEXT NOT NULL,
                company TEXT NOT NULL,
                company_type TEXT NOT NULL,
                region TEXT NOT NULL,
                city TEXT NOT NULL,
                role_track TEXT NOT NULL,
                recruit_type TEXT NOT NULL DEFAULT '全职',
                salary_text TEXT NOT NULL DEFAULT '面议',
                salary_min_k REAL NOT NULL DEFAULT -1,
                salary_max_k REAL NOT NULL DEFAULT -1,
                salary_pass INTEGER NOT NULL DEFAULT 1,
                wlb_status TEXT NOT NULL DEFAULT 'unknown',
                wlb_evidence TEXT NOT NULL DEFAULT '[]',
                risk_tags TEXT NOT NULL DEFAULT '[]',
                education TEXT NOT NULL DEFAULT '本科及以上',
                match_score INTEGER NOT NULL DEFAULT 50,
                match_tags TEXT NOT NULL DEFAULT '[]',
                description TEXT NOT NULL DEFAULT '',
                apply_url TEXT NOT NULL DEFAULT '',
                published_at TEXT NOT NULL DEFAULT '',
                deadline_at TEXT NOT NULL DEFAULT '',
                fetched_at TEXT NOT NULL,
                is_new INTEGER NOT NULL DEFAULT 1,
                app_status TEXT NOT NULL DEFAULT 'inbox',
                user_note TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_jobs_dedup ON jobs(dedup_key);
            CREATE INDEX IF NOT EXISTS idx_jobs_region ON jobs(region);
            CREATE INDEX IF NOT EXISTS idx_jobs_company_type ON jobs(company_type);
            CREATE INDEX IF NOT EXISTS idx_jobs_role_track ON jobs(role_track);
            CREATE INDEX IF NOT EXISTS idx_jobs_match ON jobs(match_score DESC);
            CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(app_status);

            CREATE TABLE IF NOT EXISTS crawl_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                status TEXT NOT NULL,
                total_fetched INTEGER NOT NULL DEFAULT 0,
                new_count INTEGER NOT NULL DEFAULT 0,
                updated_count INTEGER NOT NULL DEFAULT 0,
                source_summary TEXT NOT NULL DEFAULT '{}'
            );
            """
        )


        columns = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
        if "source_details" not in columns:
            conn.execute("ALTER TABLE jobs ADD COLUMN source_details TEXT NOT NULL DEFAULT '{}' ")


def mark_all_seen() -> None:
    with get_conn() as conn:
        conn.execute("UPDATE jobs SET is_new = 0 WHERE is_new = 1")


def upsert_jobs(records: List[Dict[str, Any]], mark_new: bool = True) -> Dict[str, int]:
    """Upsert jobs while preserving user app_status and user_note."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    new_count = 0
    updated_count = 0

    with get_conn() as conn:
        for rec in records:
            existing = conn.execute(
                "SELECT id, app_status, user_note, description FROM jobs WHERE id = ? OR dedup_key = ? LIMIT 1",
                (rec["id"], rec["dedup_key"]),
            ).fetchone()

            if existing:
                # Keep richer description if new one is shorter
                desc = rec["description"] if len(rec["description"]) >= len(existing["description"]) else existing["description"]
                conn.execute(
                    """
                    UPDATE jobs SET
                        source_label = ?,
                        company_type = ?,
                        region = ?,
                        city = ?,
                        role_track = ?,
                        recruit_type = ?,
                        salary_text = ?,
                        salary_min_k = ?,
                        salary_max_k = ?,
                        salary_pass = ?,
                        wlb_status = ?,
                        wlb_evidence = ?,
                        risk_tags = ?,
                        education = ?,
                        match_score = ?,
                        match_tags = ?,
                        description = ?,
                        apply_url = CASE WHEN ? != '' THEN ? ELSE apply_url END,
                        published_at = CASE WHEN ? != '' THEN ? ELSE published_at END,
                        deadline_at = CASE WHEN ? != '' THEN ? ELSE deadline_at END,
                        fetched_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        rec["source_label"],
                        rec["company_type"],
                        rec["region"],
                        rec["city"],
                        rec["role_track"],
                        rec["recruit_type"],
                        rec["salary_text"],
                        rec["salary_min_k"],
                        rec["salary_max_k"],
                        rec["salary_pass"],
                        rec["wlb_status"],
                        json.dumps(rec["wlb_evidence"], ensure_ascii=False),
                        json.dumps(rec["risk_tags"], ensure_ascii=False),
                        rec["education"],
                        rec["match_score"],
                        json.dumps(rec["match_tags"], ensure_ascii=False),
                        desc,
                        rec["apply_url"],
                        rec["apply_url"],
                        rec["published_at"],
                        rec["published_at"],
                        rec["deadline_at"],
                        rec["deadline_at"],
                        now,
                        now,
                        existing["id"],
                    ),
                )
                updated_count += 1
            else:
                conn.execute(
                    """
                    INSERT INTO jobs (
                        id, dedup_key, source, source_label, title, company, company_type,
                        region, city, role_track, recruit_type, salary_text, salary_min_k,
                        salary_max_k, salary_pass, wlb_status, wlb_evidence, risk_tags,
                        education, match_score, match_tags, description, apply_url,
                        published_at, deadline_at, fetched_at, is_new, app_status,
                        user_note, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rec["id"],
                        rec["dedup_key"],
                        rec["source"],
                        rec["source_label"],
                        rec["title"],
                        rec["company"],
                        rec["company_type"],
                        rec["region"],
                        rec["city"],
                        rec["role_track"],
                        rec["recruit_type"],
                        rec["salary_text"],
                        rec["salary_min_k"],
                        rec["salary_max_k"],
                        rec["salary_pass"],
                        rec["wlb_status"],
                        json.dumps(rec["wlb_evidence"], ensure_ascii=False),
                        json.dumps(rec["risk_tags"], ensure_ascii=False),
                        rec["education"],
                        rec["match_score"],
                        json.dumps(rec["match_tags"], ensure_ascii=False),
                        rec["description"],
                        rec["apply_url"],
                        rec["published_at"],
                        rec["deadline_at"],
                        now,
                        1 if mark_new else 0,
                        rec.get("app_status", "inbox"),
                        rec.get("user_note", ""),
                        now,
                    ),
                )
                new_count += 1
            if rec.get("source_details"):
                conn.execute("UPDATE jobs SET source_details = ? WHERE id = ?",
                             (json.dumps(rec["source_details"], ensure_ascii=False),
                              existing["id"] if existing else rec["id"]))

    return {"new_count": new_count, "updated_count": updated_count}


def record_crawl_run(
    started_at: str,
    status: str,
    total_fetched: int,
    new_count: int,
    updated_count: int,
    source_summary: Dict[str, Any],
) -> None:
    finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO crawl_runs (started_at, finished_at, status, total_fetched, new_count, updated_count, source_summary)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                started_at,
                finished_at,
                status,
                total_fetched,
                new_count,
                updated_count,
                json.dumps(source_summary, ensure_ascii=False),
            ),
        )


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    info = dict(SOURCE_INFO.get(d["apply_url"], {})) if d["source"] in ("iguopin","beisen") else {}
    info.update(json.loads(d.pop("source_details", "{}")))
    d.update(info)
    if d["source"] == "beisen" and "/zpdetail/" in d["apply_url"] and d["company"] in ("汇川技术", "迈瑞医疗"):
        d["directory_only"] = True
        d["apply_url"] = ("https://recruit.inovance.com/#/social/jobs" if d["company"] == "汇川技术"
                          else "https://mindray.zhiye.com/")
        d.update(published_at="", recruit_type="未注明", city="未注明", region="其他")
    if d.get("directory_only") and d["company"] not in ("汇川技术", "迈瑞医疗"):
        d.pop("directory_only", None)
    raw_locs = info.get("locations") or [d["city"]]
    # 存量脏数据在此清洗：省份名/英文碎片不进 locations，城市只留真实中文城市
    cleaned = analyzer.clean_locations([d["city"]] + list(raw_locs))
    d["city"] = analyzer.canonical_city(d["city"])
    if analyzer.is_real_city(d["city"]) and d["city"] not in cleaned:
        cleaned.insert(0, d["city"])
    d["locations"] = cleaned or [d["city"]]
    if d["city"] not in d["locations"]:
        d["city"] = d["locations"][0]
    # region 以省为单位：优先真实城市所属省，其次原始地点里的省份，最后存量 region
    region = analyzer.normalize_location(d["city"])[0]
    if region == "其他":
        region = analyzer.normalize_location(" ".join(str(c) for c in raw_locs))[0]
    if region == "其他" and d.get("region") in analyzer.PROVINCES:
        region = d["region"]
    d["region"] = region
    d.update(analyzer.review_fields(*(d[key] for key in (
        "title", "company", "source", "description", "education", "company_type", "region",
        "role_track", "salary_min_k", "salary_text", "recruit_type"
    ))))
    if d["source"] == "iguopin":
        d["source_label"] = "国聘网"
    return d


def query_jobs(filters: Dict[str, Any]) -> Dict[str, Any]:
    q = (filters.get("q") or "").strip()
    region = filters.get("region")
    company_type = filters.get("company_type")
    app_status = filters.get("app_status")

    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY fetched_at DESC").fetchall()
        last_runs = conn.execute("SELECT * FROM crawl_runs ORDER BY id DESC LIMIT 6").fetchall()

    runs_list = []
    for r in last_runs:
        rd = dict(r)
        try:
            rd["source_summary"] = json.loads(rd["source_summary"])
        except Exception:
            rd["source_summary"] = {}
        runs_list.append(rd)

    all_jobs = [_row_to_dict(r) for r in rows]

    # Compute truthful KPI stats from evaluated records (respecting direct/active/archived)
    today_str = datetime.now().date().isoformat()
    stat_pool = [
        j for j in all_jobs
        if (filters.get("direct") != "1" or not j.get("directory_only"))
        and (filters.get("active") != "1" or not j.get("deadline_at") or j["deadline_at"] >= today_str)
    ]
    # 全国池：total 为全国在招，湖北/广东/江苏为理想三省分项（以省为单位）
    nationwide_pool = [j for j in stat_pool if j["app_status"] != "archived"]
    computed_stats = {
        "total": len(nationwide_pool),
        "hubei": sum(1 for j in nationwide_pool if j["region"] == "湖北" or any(analyzer.normalize_location(c)[0] == "湖北" for c in j["locations"])),
        "guangdong": sum(1 for j in nationwide_pool if j["region"] == "广东" or any(analyzer.normalize_location(c)[0] == "广东" for c in j["locations"])),
        "jiangsu": sum(1 for j in nationwide_pool if j["region"] == "江苏" or any(analyzer.normalize_location(c)[0] == "江苏" for c in j["locations"])),
        "soe": sum(1 for j in nationwide_pool if j["company_type"] == "央国企"),
        "mnc": sum(1 for j in nationwide_pool if j["company_type"] == "外企"),
        "priv": sum(1 for j in nationwide_pool if j["company_type"] == "私企"),
        "double_weekend": sum(1 for j in nationwide_pool if j["wlb_status"] == "confirmed_double"),
        "new_today": sum(1 for j in nationwide_pool if j["is_new"]),
        "saved": sum(1 for j in all_jobs if j["app_status"] == "saved"),
        "applied": sum(1 for j in all_jobs if j["app_status"] == "applied"),
        "interviewing": sum(1 for j in all_jobs if j["app_status"] in ("assessment", "interview")),
        "offers": sum(1 for j in all_jobs if j["app_status"] == "offer"),
    }

    jobs = all_jobs
    if app_status and app_status != "全部":
        jobs = [j for j in jobs if j["app_status"] == app_status]
    elif filters.get("include_archived") != "1":
        jobs = [j for j in jobs if j["app_status"] != "archived"]
    if filters.get("only_new") == "1":
        jobs = [j for j in jobs if j["is_new"]]
    if filters.get("active") == "1":
        jobs = [j for j in jobs if not j["deadline_at"] or j["deadline_at"] >= today_str]
    if company_type and company_type != "全部":
        jobs = [j for j in jobs if j["company_type"] == company_type]
    if filters.get("direct") == "1":
        jobs = [j for j in jobs if not j.get("directory_only")]
    regions = {region} if region and region not in ("全部", "target", "全国") else set()
    if not regions and (region == "target" or filters.get("only_target_regions") == "1"):
        regions = {"湖北", "广东", "江苏"}
    cities = set()
    visible = []
    for j in jobs:
        matching = [city for city in j["locations"]
                    if not regions or analyzer.normalize_location(city)[0] in regions]
        if not matching and regions and j["region"] in regions:
            matching = list(j["locations"])  # 只有省份、无具体城市的岗位也归该省
        if not matching:
            continue
        cities.update(c for c in matching if analyzer.is_real_city(c))
        if filters.get("city") and filters["city"] not in matching:
            continue
        j["city"] = filters.get("city") or (j["city"] if j["city"] in matching else matching[0])
        city_region = analyzer.normalize_location(j["city"])[0]
        if city_region != "其他":
            j["region"] = city_region
        visible.append(j)
    cities = sorted(cities)
    jobs = visible
    for key in ("role_track", "recruit_type", "education"):
        val = filters.get(key)
        if val and val != "全部":
            jobs = [j for j in jobs if j[key] == val or
                    (key == "education" and j[key] == val + "及以上")]
    for term in q.casefold().split():
        jobs = [j for j in jobs if analyzer.has_keyword(" ".join(j["locations"]) + " " + " ".join(j[k] for k in
                ("title", "company", "city", "description", "role_track", "region", "education")).casefold(), term)]
    if filters.get("only_campus") == "1":
        jobs = [j for j in jobs if j["recruit_type"] == "校招"]
    if filters.get("salary_10k") == "1":
        jobs = [j for j in jobs if j["salary_pass"]]
    salary = filters.get("salary")
    if salary == "target":
        jobs = [j for j in jobs if j["salary_pass"]]
    elif salary in ("10", "12", "15", "20"):
        jobs = [j for j in jobs if j["salary_min_k"] >= int(salary)]
    elif salary == "talk":
        jobs = [j for j in jobs if j["salary_text"] == "面议"]
    if filters.get("hide_risk") == "1":
        jobs = [j for j in jobs if j["wlb_status"] != "risk"]
    if filters.get("only_double") == "1":
        jobs = [j for j in jobs if j["wlb_status"] == "confirmed_double"]
    posted_within = filters.get("posted_within")
    if posted_within and str(posted_within).isdigit():
        cutoff = (datetime.now().date() - timedelta(days=int(posted_within))).isoformat()
        jobs = [j for j in jobs if j["published_at"] and j["published_at"][:10] >= cutoff]
    source = filters.get("source")
    if source:
        jobs = [j for j in jobs if j["source"] == source or source in (j["source_label"] or "")]
    jobs.sort(key=lambda j: j["published_at"], reverse=True)
    sort_by = filters.get("sort", "match")
    if sort_by == "salary":
        jobs.sort(key=lambda j: j["salary_min_k"], reverse=True)
    elif sort_by == "deadline":
        jobs.sort(key=lambda j: (not j["deadline_at"] or j["deadline_at"] < datetime.now().date().isoformat(), j["deadline_at"] or "9999-12-31"))
    elif sort_by == "match":
        jobs.sort(key=lambda j: j["match_score"], reverse=True)
        # Show one role per employer in the first few results when scores are close.
        featured, rest, seen = [], [], set()
        for job in jobs:
            if (len(featured) < 5 and job["company"] not in seen
                    and job["match_score"] >= jobs[0]["match_score"] - 10):
                featured.append(job)
                seen.add(job["company"])
            else:
                rest.append(job)
        jobs = featured + rest
    return {
        "jobs": jobs,
        "cities": cities,
        "stats": computed_stats,
        "last_run": runs_list[0] if runs_list else None,
        "crawl_history": runs_list,
    }


def update_job(job_id: str, app_status: Optional[str] = None, user_note: Optional[str] = None) -> Optional[Dict[str, Any]]:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not existing:
            return None
        new_status = app_status if (app_status in VALID_STATUSES) else existing["app_status"]
        new_note = user_note if user_note is not None else existing["user_note"]
        conn.execute(
            "UPDATE jobs SET app_status = ?, user_note = ?, updated_at = ? WHERE id = ?",
            (new_status, new_note, now, job_id),
        )
        updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return _row_to_dict(updated) if updated else None


def delete_job(job_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        return cur.rowcount > 0


def list_tracked_jobs() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM jobs WHERE app_status != 'inbox' ORDER BY updated_at DESC"
        ).fetchall()
    return [_row_to_dict(r) for r in rows]
