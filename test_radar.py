"""Offline regression tests. Never write to the working job database."""
import gc
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import analyzer
import crawler
import db


class ContentTests(unittest.TestCase):
    def test_html_text(self):
        raw = "【岗位职责】<p>设计&#xa0;A&amp;B</p><div>精度\u200b &lt; 3μm</div>&amp;#160;"
        self.assertEqual(analyzer.clean_html_text(raw), "【岗位职责】\n设计 A&B\n精度 < 3μm")

    def test_encoding(self):
        for charset in ("utf-8-sig", "gb18030"):
            self.assertEqual(crawler._decode_json('{"name":"调度"}'.encode(charset)), {"name":"调度"})

    def test_salary(self):
        self.assertFalse(analyzer.parse_salary("8-12k")["salary_pass"])
        self.assertTrue(analyzer.parse_salary("10-12K")["salary_pass"])
        self.assertEqual(analyzer.parse_salary("1.5-2万/月")["salary_min_k"], 15)
        text = analyzer.parse_salary("14-18K·14薪")["salary_text"]
        self.assertEqual(analyzer.parse_salary(text)["salary_min_k"], 14)

    def test_weekend_evidence(self):
        for text, expected in [("五险一金，不加班", "unknown"), ("无需倒班，周末双休","confirmed_double"),
                               ("单双休", "risk"), ("非双休", "risk"), ("", "unknown")]:
            self.assertEqual(analyzer.analyze_wlb(text, "央国企")[0], expected)

    def test_profile(self):
        job = analyzer.enrich_job(dict(title="机械设计工程师", education="博士", location="武汉",
                                      description="仿真分析", salary_text="15-30K"))
        self.assertLess(job["match_score"], 30)
        self.assertFalse(analyzer.has_keyword("sometimes", "mes"))


class ListingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        orig = db.DB_PATH
        db.DB_PATH = str(Path(tmp.name) / "test.db")
        self.addCleanup(tmp.cleanup)
        self.addCleanup(gc.collect)
        self.addCleanup(setattr,db,"DB_PATH",orig)
        db.init_db()
        db.init_db()
        self.record = analyzer.enrich_job(dict(source="iguopin", title="工业工程师", company="测试企业",
                                description="工作职责：&#xa0;排程", location="苏州", salary_text="8-12K",
                                education="硕士", recruit_type="校招"))
        self.record["source_details"] = {"locations":["苏州","广州"], "experience":"应届生"}
        db.upsert_jobs([self.record])

    def test_multicity(self):
        for region, city in [("广东","广州"),("江苏","苏州")]:
            jobs = db.query_jobs({"region":region, "city":city, "q":"工业 排程"})["jobs"]
            self.assertEqual(len(jobs),1)
            self.assertEqual(jobs[0]["city"],city)
        for filters in [{"salary":"target"},{"region":"湖北"},{"only_double":"1"}]:
            self.assertFalse(db.query_jobs(filters)["jobs"])

    def test_sync_preserves_tracking(self):
        db.update_job(self.record["id"],"interview","中文备注")
        db.upsert_jobs([self.record])
        result = db.list_tracked_jobs()[0]
        self.assertEqual(result["user_note"], "中文备注")
        self.assertEqual(result["app_status"], "interview")

    def test_deadline(self):
        self.record["deadline_at"]="2000-01-01"
        db.upsert_jobs([self.record])
        self.assertEqual(db.query_jobs({"active":"1"})["jobs"],[])
        self.assertEqual(len(db.query_jobs({})["jobs"]),1)

    def test_city_normalization_and_stats_invariance(self):
        self.assertEqual(analyzer.canonical_city("武汉市"), "武汉")
        self.assertEqual(analyzer.canonical_city("珠海市"), "珠海")
        r2 = analyzer.enrich_job(dict(source="iguopin", title="结构工程师", company="中电研究所有限公司",
                                      description="工作职责：结构设计，周末双休", location="武汉市", salary_text="14-18K",
                                      education="硕士", recruit_type="校招"))
        r2["source_details"] = {"locations": ["武汉", "武汉市"]}
        db.upsert_jobs([r2])
        res_all = db.query_jobs({"region": "target"})
        self.assertNotIn("武汉市", res_all["cities"])
        self.assertIn("武汉", res_all["cities"])
        self.assertEqual(r2["region"], "湖北")  # 以省为单位，武汉归湖北
        self.assertEqual(res_all["stats"]["hubei"], 1)
        res_soe = db.query_jobs({"region": "target", "company_type": "央国企"})
        self.assertEqual(res_soe["stats"]["priv"], res_all["stats"]["priv"])
        self.assertTrue(len(res_soe["jobs"][0].get("match_reasons", [])) >= 2)


    def test_snapshot_sanitization_and_roundtrip(self):
        import build_site
        db.update_job(self.record["id"], "interview", "私密备注XYZ")
        orig_snap = build_site.SNAPSHOT_PATH
        with tempfile.TemporaryDirectory() as tmpd:
            build_site.SNAPSHOT_PATH = str(Path(tmpd) / "snapshot.json")
            try:
                snap = build_site.export_snapshot("https://github.com/test/repo")
                self.assertEqual(len(snap["jobs"]), 1)
                self.assertEqual(snap["jobs"][0]["app_status"], "inbox")
                self.assertEqual(snap["jobs"][0]["user_note"], "")
            finally:
                build_site.SNAPSHOT_PATH = orig_snap

    def test_location_cleaning(self):
        # 省-市取市，省份永不当城市
        self.assertEqual(analyzer.normalize_location("湖北-武汉"), ("湖北", "武汉"))
        self.assertEqual(analyzer.normalize_location("湖北"), ("湖北", "未注明"))
        self.assertEqual(analyzer.normalize_location("江苏省"), ("江苏", "未注明"))
        # 英文城市名映射中文
        self.assertEqual(analyzer.normalize_location("Changsha"), ("湖南", "长沙"))
        self.assertEqual(analyzer.normalize_location("Hefei, Anhui"), ("安徽", "合肥"))
        self.assertEqual(analyzer.normalize_location("Suzhou, Jiangsu"), ("江苏", "苏州"))
        self.assertEqual(analyzer.normalize_location("Xi'an"), ("陕西", "西安"))
        # 英文碎片不进城市
        for frag in ("Bao", "He", "Su"):
            self.assertEqual(analyzer.normalize_location(frag), ("其他", "未注明"))
            self.assertFalse(analyzer.is_real_city(frag))
        self.assertFalse(analyzer.is_real_city("湖北"))
        self.assertFalse(analyzer.is_real_city("海外"))
        self.assertTrue(analyzer.is_real_city("武汉"))
        self.assertTrue(analyzer.is_real_city("北京"))
        self.assertFalse(analyzer.is_real_city("东城区"))
        self.assertEqual(analyzer.clean_locations(["北京-东城区", "广东-韶关-仁化县"]), ["北京", "韶关"])
        # locations 清洗：省份/碎片/海外剔除，只留真实中文城市
        self.assertEqual(
            analyzer.clean_locations(["湖北-武汉", "湖南", "Changsha", "Bao", "海外", "苏州市"]),
            ["武汉", "长沙", "苏州"],
        )
        self.assertEqual(analyzer.clean_locations(["湖北", "He"]), [])

    def test_dirty_locations_not_in_city_options(self):
        dirty = analyzer.enrich_job(dict(source="iguopin", title="工艺工程师", company="测试企业二",
                                description="工艺", location="湖北", salary_text="10-12K",
                                education="硕士", recruit_type="校招"))
        dirty["source_details"] = {"locations": ["湖北", "Bao", "Changsha"]}
        db.upsert_jobs([dirty])
        res = db.query_jobs({})
        for bad in ("湖北", "Bao", "Changsha", "He", "Su", "未注明", "海外"):
            self.assertNotIn(bad, res["cities"])
        self.assertIn("长沙", res["cities"])
        # 只有省份、无具体城市的岗位归该省，城市为未注明且不进城市下拉
        prov_only = analyzer.enrich_job(dict(source="iguopin", title="结构工程师", company="测试企业三",
                                description="结构", location="湖北", salary_text="10-12K",
                                education="硕士", recruit_type="校招"))
        prov_only["source_details"] = {"locations": ["湖北"]}
        db.upsert_jobs([prov_only])
        res_hb = db.query_jobs({"region": "湖北"})
        hb_job = [j for j in res_hb["jobs"] if j["id"] == prov_only["id"]]
        self.assertEqual(len(hb_job), 1)
        self.assertEqual(hb_job[0]["city"], "未注明")
        self.assertNotIn("湖北", res_hb["cities"])


if __name__ == "__main__":
    unittest.main()
