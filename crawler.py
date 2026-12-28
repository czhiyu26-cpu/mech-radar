"""Multi-source live recruitment crawler (100% public, unauthenticated official APIs).

Nationwide mechanical/manufacturing coverage; the user's ideal regions
(湖北/广东/江苏) are crawled deeper and ranked first, never used as a filter:
1. 国聘网 (gp-api.iguopin.com)         — 央国企、研究院、重点制造企业 (全国各省地区码)
2. 博世集团 (SmartRecruiters API)      — 外企德资标杆 (全国)
3. 大陆集团 & 艾利丹尼森 (SmartRecruiters) — 外企制造业 (全国)
4. 北森公开接口企业官网直招 — 汇川/迈瑞/精测电子/宏山激光/豪迈/史陶比尔/法士特/英洛华/湖北星辰/容百/东山精密 (全国，host 经公开招聘页核实)
"""

from __future__ import annotations

import json
import ssl
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

import analyzer
import db

SSL_CTX = ssl.create_default_context()
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)


def _decode_json(data: bytes, charset=None) -> Any:
    try:
        return json.loads(data)
    except UnicodeDecodeError:
        encoding = (charset or "").lower()
        return json.loads(data.decode(encoding if encoding in ("gbk", "gb2312", "gb18030", "big5") else "gb18030"))


def _http_get_json(url: str, timeout: int = 10) -> Any:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
        return _decode_json(resp.read(), resp.headers.get_content_charset())


def _http_post_json(url: str, payload: Dict[str, Any], timeout: int = 10, extra_headers: Optional[Dict[str, str]] = None) -> Any:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json;charset=UTF-8",
    }
    if extra_headers:
        headers.update(extra_headers)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
        return _decode_json(resp.read(), resp.headers.get_content_charset())


# ---------------------------------------------------------------------------
# Source 1: 国聘网 (SOEs / Central SOEs / Research Institutes / Key Mfg)
# ---------------------------------------------------------------------------
# 理想三省：抓得更深（大 page_size + 全关键词）；湖北用省代码深抓，归类以省为单位
IGUOPIN_TARGET_DISTRICTS = [
    ("湖北", ["000000.420000"]),
    ("广东", ["000000.440000"]),
    ("江苏", ["000000.320000"]),
]

# 全国其他省份：核心关键词 + 小 page_size 控制总量（省代码 000000.XX0000）
IGUOPIN_NATIONWIDE_DISTRICTS = [
    ("北京", "110000"), ("天津", "120000"), ("河北", "130000"), ("山西", "140000"),
    ("内蒙古", "150000"), ("辽宁", "210000"), ("吉林", "220000"), ("黑龙江", "230000"),
    ("上海", "310000"), ("浙江", "330000"), ("安徽", "340000"), ("福建", "350000"),
    ("江西", "360000"), ("山东", "370000"), ("河南", "410000"), ("湖南", "430000"), ("广西", "450000"), ("海南", "460000"), ("重庆", "500000"),
    ("四川", "510000"), ("贵州", "520000"), ("云南", "530000"), ("西藏", "540000"),
    ("陕西", "610000"), ("甘肃", "620000"), ("青海", "630000"), ("宁夏", "640000"),
    ("新疆", "650000"),
]

IGUOPIN_KEYWORDS_NATIONWIDE = ["工艺", "结构", "机械", "智能制造", "工业工程", "设备", "自动化"]

IGUOPIN_KEYWORDS_FAST = ["工艺", "结构", "智能制造", "工业工程", "机械", "设备", "自动化", "质量", "模具", "生产计划", "制造工程", "排程", "MES"]
IGUOPIN_KEYWORDS_FULL = ["工艺", "结构", "智能制造", "工业工程", "机械", "排程", "生产计划", "制造工程", "MES", "设备", "自动化", "质量", "模具", "测试工程师", "项目工程师", "机器人", "机电"]


def crawl_iguopin(full_mode: bool = False) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    url = "https://gp-api.iguopin.com/api/jobs/v1/list"
    keywords = IGUOPIN_KEYWORDS_FULL if full_mode else IGUOPIN_KEYWORDS_FAST
    target_page_size = 20 if full_mode else 12
    nationwide_page_size = 10 if full_mode else 6
    tasks = [
        (rname, dcode, kw, target_page_size)
        for rname, dcode in IGUOPIN_TARGET_DISTRICTS for kw in keywords
    ] + [
        (rname, [f"000000.{code}"], kw, nationwide_page_size)
        for rname, code in IGUOPIN_NATIONWIDE_DISTRICTS
        for kw in IGUOPIN_KEYWORDS_NATIONWIDE
    ]

    raw_items: List[Dict[str, Any]] = []
    errors: List[str] = []

    def _fetch_one(rname: str, dcode: List[str], kw: str, page_size: int) -> List[Dict[str, Any]]:
        res = _http_post_json(
            url,
            {"job_name": kw, "district": dcode, "page": 1, "page_size": page_size},
            timeout=10,
            extra_headers={"Device": "pc", "Subsite": "cujiuye", "Version": "5.0.0"},
        )
        items = (res.get("data") or {}).get("list") or []
        for it in items:
            it["_hint_region"] = rname
        return items

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(_fetch_one, r, d, k, ps): (r, k) for r, d, k, ps in tasks}
        for fut in as_completed(futs):
            try:
                raw_items.extend(fut.result())
            except Exception as exc:
                errors.append(str(exc)[:80])

    seen_ids = set()
    kept: List[Dict[str, Any]] = []
    for it in raw_items:
        jid = str(it.get("job_id") or "")
        if not jid or jid in seen_ids:
            continue
        seen_ids.add(jid)

        title = (it.get("job_name") or "").strip()
        desc = it.get("contents") or ""
        if not title or not analyzer.is_mechanical_relevant(title, desc):
            continue

        # Location extraction
        dlist = it.get("district_list") or []
        loc_candidates = [d.get("area_cn") or "" for d in dlist if isinstance(d, dict)]
        loc_str = " ".join(loc_candidates) or it.get("_hint_region") or ""
        # Prefer target region city if job lists multiple cities
        picked_loc = loc_str
        for c in loc_candidates:
            reg, _ = analyzer.normalize_location(c)
            if reg in ("湖北", "广东", "江苏"):
                picked_loc = c
                break

        recruit_cn = it.get("recruitment_type_cn") or it.get("nature_cn") or "全职"
        if it.get("is_graduates") in (1, "1", True):
            recruit_cn = "校招"
        elif "校" in recruit_cn:
            recruit_cn = "校招"
        elif "社" in recruit_cn:
            recruit_cn = "社招"

        enriched = analyzer.enrich_job(
            {
                "source": "iguopin",
                "source_label": "国聘网 · 央国企",
                "external_id": jid,
                "title": title,
                "company": it.get("company_name") or "国聘企业",
                "location": picked_loc,
                "recruit_type": recruit_cn,
                "min_wage": it.get("min_wage") or 0,
                "max_wage": it.get("max_wage") or 0,
                "months": it.get("months") or 12,
                "is_negotiable": bool(it.get("is_negotiable")) or ((it.get("min_wage") or 0) == 0),
                "education": it.get("education_cn") or "未注明",
                "description": desc,
                "apply_url": f"https://www.iguopin.com/job/detail?id={jid}",
                "published_at": (it.get("start_time") or "")[:10],
                "deadline_at": (it.get("end_time") or "")[:10],
            }
        )
        enriched["source_details"] = {
            "locations": analyzer.clean_locations(loc_candidates) or [enriched["city"]],
            "experience": it.get("experience_cn") or "",
        }
        kept.append(enriched)

    meta = {
        "raw": len(raw_items),
        "kept": len(kept),
        "error": errors[0] if errors else "",
    }
    return kept, meta


# ---------------------------------------------------------------------------
# Source 2 & 3: SmartRecruiters Public API (Bosch, Continental, AveryDennison)
# ---------------------------------------------------------------------------
def _fetch_sr_detail(company_id: str, posting_id: str) -> Tuple[str, str]:
    """Fetch full JD text + official postingUrl from SmartRecruiters."""
    try:
        det = _http_get_json(
            f"https://api.smartrecruiters.com/v1/companies/{company_id}/postings/{posting_id}",
            timeout=9,
        )
        sections = (det.get("jobAd") or {}).get("sections") or {}
        parts = []
        for key, label in [
            ("jobDescription", "【岗位职责】"),
            ("qualifications", "【任职要求】"),
            ("additionalInformation", "【补充说明】"),
        ]:
            sec = sections.get(key)
            if isinstance(sec, dict) and sec.get("text"):
                parts.append(f"{label}\n{analyzer.clean_html_text(sec['text'])}")
        url = det.get("postingUrl") or det.get("applyUrl") or f"https://jobs.smartrecruiters.com/{company_id}/{posting_id}"
        return ("\n\n".join(parts), url)
    except Exception:
        return ("", f"https://jobs.smartrecruiters.com/{company_id}/{posting_id}")


def crawl_smartrecruiters_company(
    company_id: str,
    company_cn: str,
    source_label: str,
    limit: int = 100,
    max_details: int = 24,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    try:
        url = f"https://api.smartrecruiters.com/v1/companies/{company_id}/postings?country=cn&limit={limit}"
        data = _http_get_json(url, timeout=12)
        items = data.get("content") or []
    except Exception as exc:
        return [], {"raw": 0, "kept": 0, "error": str(exc)[:80]}

    # 全国保留，只做相关性过滤；理想区域排前面，详情抓取额度优先给它们
    candidates: List[Dict[str, Any]] = []
    for it in items:
        title = (it.get("name") or "").strip()
        loc_obj = it.get("location") or {}
        loc_str = f"{loc_obj.get('city') or ''} {loc_obj.get('address') or ''} {loc_obj.get('fullLocation') or ''}"
        region, _ = analyzer.normalize_location(f"{loc_str} {title}")
        it["_region"] = region
        func_label = ((it.get("function") or {}).get("label") or "").lower()
        # Keep engineering, manufacturing, supply chain, quality, operations, R&D
        if not (
            analyzer.is_mechanical_relevant(title, func_label)
            or any(k in func_label for k in ("engineering", "manufacturing", "supply", "production", "operations", "quality", "research"))
        ):
            continue
        # Still exclude pure non-engineering roles even in those functions
        if any(bad in title.lower() for bad in ("intern", "实习", "财务", "hr", "人事", "法务", "行政", "销售", "sales", "sap", "audit")):
            continue
        candidates.append(it)

    candidates.sort(key=lambda it: 0 if it.get("_region") in ("湖北", "广东", "江苏") else 1)
    candidates = candidates[:max_details]

    # Fetch detailed JDs in parallel
    details_map: Dict[str, Tuple[str, str]] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(_fetch_sr_detail, company_id, str(it["id"])): str(it["id"]) for it in candidates}
        for fut in as_completed(futs):
            pid = futs[fut]
            try:
                details_map[pid] = fut.result()
            except Exception:
                details_map[pid] = ("", f"https://jobs.smartrecruiters.com/{company_id}/{pid}")

    kept: List[Dict[str, Any]] = []
    for it in candidates:
        pid = str(it["id"])
        title = (it.get("name") or "").strip()
        loc_obj = it.get("location") or {}
        loc_str = f"{loc_obj.get('city') or ''} {loc_obj.get('fullLocation') or ''}".strip()
        desc, posting_url = details_map.get(pid, ("", f"https://jobs.smartrecruiters.com/{company_id}/{pid}"))
        if not desc:
            func_label = (it.get("function") or {}).get("label") or ""
            ind_label = (it.get("industry") or {}).get("label") or ""
            desc = f"外企官网直招岗位\n职能方向：{func_label}\n所属行业：{ind_label}\n点击上方“前往官网投递”查看完整岗位要求与网申通道。"

        exp_label = ((it.get("experienceLevel") or {}).get("label") or "").lower()
        recruit_type = "校招" if any(k in title.lower() or k in exp_label for k in ("graduate", "campus", "校招", "应届")) else "社招/全职"

        enriched = analyzer.enrich_job(
            {
                "source": "smartrecruiters",
                "source_label": source_label,
                "external_id": f"{company_id}:{pid}",
                "title": title,
                "company": company_cn,
                "company_type": "外企",
                "location": loc_str or title,
                "recruit_type": recruit_type,
                "is_negotiable": True,
                "education": analyzer.education_from_text(desc),
                "description": desc,
                "apply_url": posting_url,
                "published_at": (it.get("releasedDate") or "")[:10],
            }
        )
        kept.append(enriched)

    return kept, {"raw": len(items), "kept": len(kept), "error": ""}


# ---------------------------------------------------------------------------
# Source 4: 北森公开招聘接口 (汇川技术 + 迈瑞医疗 — 高薪双休制造龙头)
# ---------------------------------------------------------------------------
BEISEN_TARGETS = [
    {
        "host": "inovance.zhiye.com",
        "company": "汇川技术",
        "source_label": "汇川技术官网直招",
        "company_type": "私企",
    },
    {
        "host": "mindray.zhiye.com",
        "company": "迈瑞医疗",
        "source_label": "迈瑞医疗官网直招",
        "company_type": "私企",
    },
    # 以下 host 均经公开招聘页核实存在且在招机械/工艺岗 (2026-12-28)
    {"host": "jingce.zhiye.com", "company": "精测电子", "source_label": "精测电子官网直招", "company_type": "私企"},
    {"host": "hsglaser.zhiye.com", "company": "宏山激光", "source_label": "宏山激光官网直招", "company_type": "私企"},
    {"host": "himile.zhiye.com", "company": "豪迈科技", "source_label": "豪迈科技官网直招", "company_type": "私企"},
    {"host": "staubli.zhiye.com", "company": "史陶比尔 (Stäubli)", "source_label": "史陶比尔官网直招", "company_type": "外企"},
    {"host": "fast.zhiye.com", "company": "法士特", "source_label": "法士特官网直招", "company_type": "央国企"},
    {"host": "innuovo.zhiye.com", "company": "英洛华", "source_label": "英洛华官网直招", "company_type": "私企"},
    {"host": "hsingchen.zhiye.com", "company": "湖北星辰", "source_label": "湖北星辰官网直招", "company_type": "私企"},
    {"host": "ronbay.zhiye.com", "company": "容百科技", "source_label": "容百科技官网直招", "company_type": "私企"},
    {"host": "dsbj.zhiye.com", "company": "东山精密", "source_label": "东山精密官网直招", "company_type": "私企"},
]

BEISEN_KEYWORDS = ["工艺", "结构", "工业工程", "智能制造", "机械", "设备", "自动化", "质量", "生产计划"]


def crawl_beisen(full_mode: bool = False) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    page_size = 12 if full_mode else 8
    raw_count = 0
    kept: List[Dict[str, Any]] = []
    seen = set()
    errors: List[str] = []

    def _fetch_target(target: Dict[str, str], kw: str) -> Tuple[Dict[str, str], List[Dict[str, Any]]]:
        url = f"https://{target['host']}/api/Jobad/GetJobAdPageList"
        res = _http_post_json(url, {"PageIndex": 0, "PageSize": page_size, "KeyWords": kw}, timeout=9)
        return target, (res.get("Data") or [])

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_fetch_target, t, kw) for t in BEISEN_TARGETS for kw in BEISEN_KEYWORDS]
        for fut in as_completed(futs):
            try:
                target, rows = fut.result()
                raw_count += len(rows)
                for row in rows:
                    jid = str(row.get("JobAdId") or row.get("Id") or "")
                    key = f"{target['host']}:{jid}"
                    if not jid or key in seen:
                        continue
                    seen.add(key)

                    title = (row.get("JobAdName") or "").strip()
                    duty = (row.get("Duty") or "").strip()
                    req = (row.get("Require") or "").strip()
                    desc = ""
                    if duty:
                        desc += f"【岗位职责】\n{duty}\n\n"
                    if req:
                        desc += f"【任职要求】\n{req}"
                    desc = desc.strip()

                    if not title or not analyzer.is_mechanical_relevant(title, desc):
                        continue

                    locs = row.get("LocNames") or []
                    loc_str = " ".join(locs) if isinstance(locs, list) and locs else ""
                    if not loc_str:
                        # Use only cities in the posting, never the company headquarters.
                        r_try, c_try = analyzer.normalize_location(title)
                        loc_str = c_try if r_try != "其他" else "未注明"

                    post_date = str(row.get("PostDate") or "")[:10]
                    if post_date.startswith("0001"):
                        post_date = ""

                    recruit_type = "校招" if any(k in title for k in ("校招", "应届", "2026届", "2027届")) else "未注明"
                    url = f"https://{target['host']}/zpdetail/{jid}"
                    if target["host"] == "mindray.zhiye.com" and row.get("Id"):
                        channel = {"1":"social", "2":"campus", "8":"intern"}.get(str(row.get("CategoryId")))
                        if channel:
                            url = f"https://mindray.zhiye.com/{channel}/detail?jobAdId={row['Id']}"
                            recruit_type = {"social":"社招", "campus":"校招", "intern":"实习"}[channel]
                    edu = analyzer.education_from_text(req or desc)

                    enriched = analyzer.enrich_job(
                        {
                            "source": "beisen",
                            "source_label": target["source_label"],
                            "external_id": key,
                            "title": title,
                            "company": target["company"],
                            "company_type": target["company_type"],
                            "location": loc_str,
                            "recruit_type": recruit_type,
                            "salary_text": row.get("Salary") or "面议",
                            "is_negotiable": not bool(row.get("Salary")),
                            "education": edu,
                            "description": desc,
                            "apply_url": url,
                            "published_at": post_date,
                        }
                    )
                    if locs:
                        enriched["source_details"] = {"locations": analyzer.clean_locations(locs) or [enriched["city"]]}
                    kept.append(enriched)
            except Exception as exc:
                errors.append(str(exc)[:80])

    return kept, {
        "raw": raw_count,
        "kept": len(kept),
        "error": errors[0] if errors else "",
    }


def run_all_crawlers(
    progress_cb: Optional[Callable[[str], None]] = None,
    full_mode: bool = False,
) -> Dict[str, Any]:
    """Run all verified live crawlers concurrently and persist to SQLite."""
    db.init_db()
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.time()

    if progress_cb:
        progress_cb("正在并行抓取全国岗位：国聘网（央国企）· 博世/大陆/艾利丹尼森（外企）· 北森企业官网直招（汇川/迈瑞/精测/宏山/豪迈/史陶比尔/法士特等）...")

    all_records: List[Dict[str, Any]] = []
    source_summary: Dict[str, Any] = {}

    with ThreadPoolExecutor(max_workers=5) as pool:
        fut_map = {
            pool.submit(crawl_iguopin, full_mode): "iguopin",
            pool.submit(
                crawl_smartrecruiters_company,
                "BoschGroup",
                "博世集团 (Bosch)",
                "博世官网直招",
                200 if full_mode else 150,
                48 if full_mode else 36,
            ): "bosch",
            pool.submit(
                crawl_smartrecruiters_company,
                "Continental",
                "大陆集团 (Continental)",
                "大陆集团官网",
                100,
                24,
            ): "continental",
            pool.submit(
                crawl_smartrecruiters_company,
                "AveryDennison",
                "艾利丹尼森 (Avery Dennison)",
                "外企官网直招",
                100,
                20,
            ): "mnc_extra",
            pool.submit(crawl_beisen, full_mode): "beisen",
        }

        completed_names = []
        for fut in as_completed(fut_map):
            key = fut_map[fut]
            try:
                recs, meta = fut.result()
                all_records.extend(recs)
                source_summary[key] = meta
            except Exception as exc:
                source_summary[key] = {"raw": 0, "kept": 0, "error": str(exc)[:100]}
            completed_names.append(key)
            if progress_cb:
                progress_cb(f"已完成 {len(completed_names)}/5 个数据源，已采集 {len(all_records)} 条机械/工艺/调度对口岗...")

    # Clear old "NEW" badges only when fresh batch actually retrieved records
    if all_records:
        db.mark_all_seen()
    counts = db.upsert_jobs(all_records, mark_new=True)

    status = "ok" if len(all_records) > 0 else "partial"
    db.record_crawl_run(
        started_at=started_at,
        status=status,
        total_fetched=len(all_records),
        new_count=counts["new_count"],
        updated_count=counts["updated_count"],
        source_summary=source_summary,
    )

    elapsed = round(time.time() - t0, 1)
    return {
        "status": status,
        "elapsed_sec": elapsed,
        "total_fetched": len(all_records),
        "new_count": counts["new_count"],
        "updated_count": counts["updated_count"],
        "source_summary": source_summary,
    }


if __name__ == "__main__":
    res = run_all_crawlers(progress_cb=print, full_mode=False)
    print(json.dumps(res, ensure_ascii=False, indent=2))
