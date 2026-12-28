"""MechRadar HTTP Server — Zero-dependency Python 3 stdlib backend.

Serves the Linear/Notion-style frontend + REST APIs for:
- Live multi-source recruitment crawling (国聘网央国企 + 外企官网直招 + 私企/制造校招)
- Filtering, sorting, KPI stats
- Personal application status tracking & notes (SQLite)
- Smart JD paste parser & manual entry
- CSV & Markdown export of tracked applications
"""

from __future__ import annotations

import csv
import io
import json
import mimetypes
import os
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict

import analyzer
import crawler
import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")

_crawl_lock = threading.Lock()
_crawl_state: Dict[str, Any] = {
    "running": False,
    "progress": "",
    "last_result": None,
    "error": "",
}


def start_background_crawl(full_mode: bool = False) -> bool:
    with _crawl_lock:
        if _crawl_state["running"]:
            return False
        _crawl_state["running"] = True
        _crawl_state["progress"] = "正在连接国聘网与外企官方招聘接口..."
        _crawl_state["error"] = ""

    def _worker() -> None:
        try:
            def _on_progress(msg: str) -> None:
                _crawl_state["progress"] = msg

            result = crawler.run_all_crawlers(progress_cb=_on_progress, full_mode=full_mode)
            _crawl_state["last_result"] = result
            _crawl_state["progress"] = f"同步完成：新增 {result['new_count']} 条，更新 {result['updated_count']} 条"
        except Exception as exc:
            _crawl_state["error"] = str(exc)
            _crawl_state["progress"] = f"抓取中断：{exc}"
        finally:
            with _crawl_lock:
                _crawl_state["running"] = False

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return True


class MechRadarHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Keep console logs clean
        pass

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, body: bytes, content_type: str, status: int = 200, filename: str = "") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        if filename:
            encoded = urllib.parse.quote(filename)
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{encoded}")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}

        if path == "/api/jobs":
            data = db.query_jobs(qs)
            data["crawl_state"] = {
                "running": _crawl_state["running"],
                "progress": _crawl_state["progress"],
                "error": _crawl_state["error"],
            }
            self._send_json(data)
            return

        if path == "/api/crawl/status":
            self._send_json(_crawl_state)
            return

        if path == "/api/export/csv":
            jobs = db.list_tracked_jobs()
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["投递状态", "岗位名称", "公司", "企业性质", "地区", "城市", "方向", "薪资", "双休评估", "推荐分", "投递链接", "个人备注", "更新时间"])
            status_map = {
                "saved": "收藏待投",
                "applied": "已网申",
                "assessment": "笔试/测评",
                "interview": "面试中",
                "offer": "Offer",
                "archived": "已归档",
            }
            for j in jobs:
                writer.writerow([
                    status_map.get(j["app_status"], j["app_status"]),
                    j["title"],
                    j["company"],
                    j["company_type"],
                    j["region"],
                    " / ".join(j["locations"]),
                    j["role_track"],
                    j["salary_text"],
                    {"confirmed_double": "明确双休", "risk": "需核实"}.get(j["wlb_status"], "未注明"),
                    f"{j['match_score']}",
                    j["apply_url"],
                    j["user_note"],
                    j["updated_at"],
                ])
            content = ("\ufeff" + buf.getvalue()).encode("utf-8")
            self._send_bytes(content, "text/csv; charset=utf-8", filename="机械硕士求职投递进度.csv")
            return

        if path == "/api/export/markdown":
            jobs = db.list_tracked_jobs()
            lines = ["# 机械硕士求职投递进度表", "", "| 状态 | 岗位 | 公司 | 性质 | 城市 | 薪资 | 备注 |", "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]
            status_map = {
                "saved": "收藏待投",
                "applied": "已网申",
                "assessment": "笔试/测评",
                "interview": "面试中",
                "offer": "Offer",
                "archived": "已归档",
            }
            for j in jobs:
                title_md = f"[{j['title']}]({j['apply_url']})" if j["apply_url"] else j["title"]
                note = (j["user_note"] or "").replace("\n", " ").replace("|", "/")
                lines.append(
                    f"| {status_map.get(j['app_status'], j['app_status'])} | {title_md} | {j['company']} | {j['company_type']} | {' / '.join(j['locations'])} | {j['salary_text']} | {note} |"
                )
            self._send_bytes("\n".join(lines).encode("utf-8"), "text/markdown; charset=utf-8", filename="机械硕士求职投递进度.md")
            return

        # Serve static frontend
        if path == "/" or path == "":
            rel_path = "index.html"
        elif path.startswith("/static/"):
            rel_path = path[len("/static/"):]
        else:
            rel_path = path.lstrip("/")

        if path.startswith("/data/"):
            data_path = os.path.normpath(os.path.join(BASE_DIR, path.lstrip("/")))
            data_root = os.path.normpath(os.path.join(BASE_DIR, "data"))
            if data_path.startswith(data_root) and os.path.isfile(data_path):
                with open(data_path, "rb") as f:
                    self._send_bytes(f.read(), "application/json; charset=utf-8")
                return

        safe_path = os.path.normpath(os.path.join(STATIC_DIR, rel_path))
        if not safe_path.startswith(STATIC_DIR) or not os.path.isfile(safe_path):
            self._send_json({"error": "Not found"}, status=404)
            return

        ctype, _ = mimetypes.guess_type(safe_path)
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype = f"{ctype}; charset=utf-8"
        with open(safe_path, "rb") as f:
            self._send_bytes(f.read(), ctype)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/crawl":
            body = self._read_json_body()
            started = start_background_crawl(full_mode=bool(body.get("full")))
            self._send_json({"started": started, "state": _crawl_state})
            return

        if path == "/api/jobs/parse-jd":
            body = self._read_json_body()
            raw_text = body.get("raw_text") or ""
            if not raw_text.strip():
                self._send_json({"error": "请先粘贴岗位 JD 文本"}, status=400)
                return
            parsed_job = analyzer.parse_pasted_jd(raw_text)
            self._send_json({"job": parsed_job})
            return

        if path == "/api/jobs/manual":
            body = self._read_json_body()
            title = (body.get("title") or "").strip()
            company = (body.get("company") or "").strip()
            if not title or not company:
                self._send_json({"error": "岗位名称和公司名称为必填项"}, status=400)
                return
            enriched = analyzer.enrich_job(
                {
                    "source": "manual",
                    "source_label": "手动录入",
                    "title": title,
                    "company": company,
                    "company_type": body.get("company_type") or "",
                    "location": body.get("city") or body.get("location") or "",
                    "role_track": body.get("role_track") or "",
                    "recruit_type": body.get("recruit_type") or "未注明",
                    "salary_text": body.get("salary_text") or "面议",
                    "education": body.get("education") or "未注明",
                    "description": body.get("description") or "",
                    "apply_url": body.get("apply_url") or "",
                }
            )
            enriched["app_status"] = body.get("app_status") or "saved"
            enriched["user_note"] = body.get("user_note") or ""
            db.upsert_jobs([enriched], mark_new=True)
            self._send_json({"ok": True, "job": enriched}, status=HTTPStatus.CREATED)
            return

        self._send_json({"error": "Not found"}, status=404)

    def do_PATCH(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith("/api/jobs/"):
            job_id = parsed.path[len("/api/jobs/"):]
            body = self._read_json_body()
            updated = db.update_job(
                job_id,
                app_status=body.get("app_status"),
                user_note=body.get("user_note"),
            )
            if not updated:
                self._send_json({"error": "Job not found"}, status=404)
                return
            self._send_json({"ok": True, "job": updated})
            return
        self._send_json({"error": "Not found"}, status=404)

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith("/api/jobs/"):
            job_id = parsed.path[len("/api/jobs/"):]
            ok = db.delete_job(job_id)
            self._send_json({"ok": ok}, status=200 if ok else 404)
            return
        self._send_json({"error": "Not found"}, status=404)


def run_server(host: str | None = None, port: int | None = None) -> None:
    db.init_db()
    env_port = os.environ.get("PORT")
    bind_host = host or os.environ.get("HOST") or ("0.0.0.0" if env_port else "127.0.0.1")
    target_port = port or (int(env_port) if env_port else 18080)
    candidates = [target_port] if env_port else [target_port, 18080, 18088, 18888, 15173, 0]
    server = None
    bound_port = target_port
    for p in candidates:
        try:
            server = ThreadingHTTPServer((bind_host, p), MechRadarHandler)
            bound_port = server.server_address[1]
            break
        except OSError:
            continue
    if server is None:
        raise RuntimeError("No available local port found.")
    print(f"MechRadar running at http://{bind_host}:{bound_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down MechRadar...")
        server.server_close()


if __name__ == "__main__":
    import sys

    arg_port = int(sys.argv[1]) if len(sys.argv) > 1 else None
    run_server(port=arg_port)
