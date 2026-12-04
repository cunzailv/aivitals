"""本地平台：一个零依赖的 HTTP 服务 + 单页工作台。

设计约束：
- 只监听 127.0.0.1，默认无鉴权，因为它跑在开发者自己的电脑上；
- 不用数据库，所有状态是 `~/.aivitals` 下的 JSON 与报告文件，删掉目录即重置；
- 配置读写走项目自己的 `.aivitals/config.json`，不碰构建产物，重装/重建都不会丢；
- 每次请求重新读配置，所以页面上改完，下一次体检立刻生效。
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import threading
import time
import traceback
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import assets, config as config_mod, engine, report, rules, score as score_mod

DATA = Path(__file__).resolve().parent / "data"
DEFAULT_CHECKS = DATA / "checks"
UI_FILE = DATA / "ui" / "app.html"
SCAN_LOCK = threading.Lock()


# ---------------------------------------------------------------- 存储

def home() -> Path:
    h = config_mod.home_dir()
    (h / "runs").mkdir(parents=True, exist_ok=True)
    return h


def _read_json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def projects() -> list[dict[str, Any]]:
    return _read_json(home() / "projects.json", [])


def save_projects(items: list[dict[str, Any]]) -> None:
    _write_json(home() / "projects.json", items)


def add_project(path: Path, name: str | None = None) -> dict[str, Any]:
    path = path.expanduser().resolve()
    items = projects()
    for p in items:
        if Path(p["path"]) == path:
            return p
    pid = hashlib.sha1(str(path).encode()).hexdigest()[:10]
    item = {"id": pid, "name": name or path.name, "path": str(path),
            "added_at": datetime.now().isoformat(timespec="seconds")}
    items.append(item)
    save_projects(items)
    return item


def runs(project_path: str | None = None) -> list[dict[str, Any]]:
    out = []
    for meta_file in sorted((home() / "runs").glob("*/meta.json"), reverse=True):
        meta = _read_json(meta_file, {})
        if not meta:
            continue
        if project_path and Path(meta.get("path", "")) != Path(project_path).expanduser().resolve():
            continue
        out.append(meta)
    return out


def run_dir(run_id: str) -> Path:
    safe = "".join(c for c in run_id if c.isalnum() or c in "-_")
    return home() / "runs" / safe


# ---------------------------------------------------------------- 体检

def run_audit(path: Path, maturity: str | None = None, checks_dir: Path = DEFAULT_CHECKS) -> dict[str, Any]:
    path = path.expanduser().resolve()
    if not path.exists():
        raise ValueError(f"路径不存在：{path}")
    started = time.time()
    with SCAN_LOCK:
        cfg = config_mod.load(path, None, home())
        outcome = engine.scan(root=path, checks_dir=checks_dir, config=cfg, data_dir=DATA,
                              docs=None, maturity=maturity, outdir=None)
        rid = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + hashlib.sha1(
            f"{path}{time.time()}".encode()).hexdigest()[:4]
        out = run_dir(rid)
        out.mkdir(parents=True, exist_ok=True)
        body = report.to_json(outcome.result, outcome.score)
        if outcome.claim_pairs:
            body["claims"] = {
                "documents": [str(d) for d, _ in outcome.claim_pairs],
                "results": [r.to_dict() for _, rs in outcome.claim_pairs for r in rs],
                "disclaimer": "未找到证据不等于没有实现；矛盾仅表示当前代码与声明不一致。",
            }
        _write_json(out / "report.json", body)
        md = report.to_markdown(outcome.result, outcome.score)
        if outcome.claim_pairs:
            from . import claims as claims_mod
            md += "\n\n" + "\n\n".join(claims_mod.to_markdown(rs, d) for d, rs in outcome.claim_pairs)
        (out / "report.md").write_text(md, encoding="utf-8")
        (out / "report.html").write_text(report.to_html(outcome.result, outcome.score), encoding="utf-8")

        prev = runs(str(path))
        meta = {
            "run_id": rid,
            "path": str(path),
            "name": path.name,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "duration_ms": int((time.time() - started) * 1000),
            "version": outcome.result.version,
            "maturity": outcome.result.profile.maturity,
            "repo_type": outcome.result.profile.repo_type,
            "score": outcome.score["total"],
            "grade": outcome.score["grade"],
            "summary": report.summary(outcome.result),
            "dimensions": outcome.score["dimensions"],
            "actions": outcome.score["actions"][:3],
            "diff": None,
            "config_sources": outcome.config_sources,
        }
        if prev:
            prev_body = _read_json(run_dir(prev[0]["run_id"]) / "report.json", {})
            if prev_body:
                from . import diff as diff_mod
                meta["diff"] = diff_mod.compare(prev_body, body)
        _write_json(out / "meta.json", meta)
        body["run_id"] = rid
        _write_json(out / "report.json", body)
        meta["report"] = body
        return meta


# ---------------------------------------------------------------- 规则与配置

def rule_rows(project_path: str | None, checks_dir: Path = DEFAULT_CHECKS) -> list[dict[str, Any]]:
    cfg = config_mod.load(Path(project_path) if project_path else None, None, home())
    checks, errs = engine.load_checks(checks_dir, None, None)
    overrides = cfg.get("severity") or {}
    ignored = set(cfg.get("ignore_rules") or [])
    rows = []
    for c in checks:
        rows.append({
            "id": c.id, "layer": c.layer, "title": c.title, "severity": overrides.get(c.id, c.severity),
            "default_severity": c.severity, "kind": c.kind, "gate": c.maturity_gate,
            "fix": c.fix, "impact": c.impact,
            "enabled": c.id not in ignored,
        })
    rows.sort(key=lambda r: (r["layer"], r["id"]))
    return rows


def project_config(project_path: str) -> dict[str, Any]:
    root = Path(project_path)
    merged = config_mod.load(root, None, home())
    raw = config_mod.read_config_file(config_mod.project_path(root))
    return {"merged": merged.data, "sources": merged.sources, "warnings": merged.warnings,
            "raw": raw, "file": str(config_mod.project_path(root))}


def update_rule(project_path: str, check_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    root = Path(project_path)
    path = config_mod.project_path(root)
    raw = config_mod.read_config_file(path)
    if "enabled" in payload:
        ignored = set(raw.get("ignore_rules") or [])
        if payload["enabled"]:
            ignored.discard(check_id)
        else:
            ignored.add(check_id)
        raw["ignore_rules"] = sorted(ignored)
    if "severity" in payload:
        sev = payload["severity"]
        table = dict(raw.get("severity") or {})
        if sev in {"P0", "P1", "P2", "P3"}:
            table[check_id] = sev
        else:
            table.pop(check_id, None)
        raw["severity"] = table
    config_mod.save(path, raw)
    return project_config(project_path)


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "aivitals"
    checks_dir: Path = DEFAULT_CHECKS

    def log_message(self, fmt, *args):  # 安静一点
        return

    def _json(self, data, status=200):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _text(self, text: str, ctype="text/html; charset=utf-8", status=200):
        raw = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> dict[str, Any]:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except ValueError:
            return {}

    def do_GET(self):
        try:
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path in {"/", "/index.html"}:
                return self._text(UI_FILE.read_text(encoding="utf-8"))
            if u.path == "/api/health":
                return self._json({"ok": True, "version": self.server_version_flag})
            if u.path == "/api/state":
                items = projects()
                default = str(Path(q.get("path", ".")).expanduser().resolve())
                if default and not any(p["path"] == default for p in items) and Path(default).exists():
                    items = items + [add_project(Path(default))]
                checks, _ = engine.load_checks(self.checks_dir, None, None)
                last = {}
                for p in items:
                    rs = runs(p["path"])
                    last[p["id"]] = rs[0] if rs else None
                return self._json({"projects": items, "last": last, "home": str(home()),
                                   "rules": len(checks), "version": self.server_version_flag,
                                   "default": default})
            if u.path == "/api/rules":
                return self._json({"rules": rule_rows(q.get("path"), self.checks_dir)})
            if u.path == "/api/config":
                return self._json(project_config(q.get("path", ".")))
            if u.path == "/api/runs":
                return self._json({"runs": runs(q.get("path")), "home": str(home())})
            if u.path == "/api/trend":
                rs = runs(q.get("path"))
                rs = sorted(rs, key=lambda r: r["created_at"])[-30:]
                return self._json({"points": [{"run_id": r["run_id"], "at": r["created_at"],
                                               "score": r["score"], "grade": r["grade"],
                                               "p0": (r.get("summary") or {}).get("p0", 0)} for r in rs]})
            if u.path.startswith("/api/runs/"):
                parts = [p for p in u.path.split("/") if p]
                # /api/runs/<id>            → report.json
                # /api/runs/<id>/file/<n>   → 报告文件
                if len(parts) == 3:
                    body = _read_json(run_dir(parts[2]) / "report.json", None)
                    if body is None:
                        return self._json({"error": "run 不存在"}, 404)
                    meta = _read_json(run_dir(parts[2]) / "meta.json", {})
                    body["meta"] = meta
                    return self._json(body)
                if len(parts) == 5 and parts[3] == "file":
                    name = parts[4]
                    if name not in {"report.md", "report.html", "report.json", "report.sarif"}:
                        return self._json({"error": "不允许的文件"}, 400)
                    f = run_dir(parts[2]) / name
                    if not f.exists():
                        return self._json({"error": "文件不存在"}, 404)
                    ctype = mimetypes.guess_type(name)[0] or "text/plain"
                    if name.endswith(".html"):
                        ctype = "text/html; charset=utf-8"
                    if name.endswith(".md"):
                        ctype = "text/markdown; charset=utf-8"
                    return self._text(f.read_text(encoding="utf-8"), ctype)
                return self._json({"error": "不支持的路由"}, 404)
            return self._json({"error": "not found"}, 404)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)

    def do_POST(self):
        try:
            u = urlparse(self.path)
            body = self._body()
            if u.path == "/api/projects":
                p = Path(body.get("path", "")).expanduser()
                if not p.exists():
                    return self._json({"error": f"路径不存在：{p}"}, 400)
                return self._json({"project": add_project(p, body.get("name"))})
            if u.path == "/api/scan":
                p = Path(body.get("path", ".")).expanduser()
                meta = run_audit(p, body.get("maturity") or None, self.checks_dir)
                if body.get("project"):
                    add_project(p)
                return self._json({"run": meta})
            if u.path.startswith("/api/rules/"):
                cid = u.path.split("/")[-1]
                path = body.get("path", ".")
                return self._json(update_rule(path, cid, body))
            return self._json({"error": "not found"}, 404)
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)

    def do_DELETE(self):
        u = urlparse(self.path)
        if u.path.startswith("/api/projects/"):
            pid = u.path.split("/")[-1]
            items = [p for p in projects() if p["id"] != pid]
            save_projects(items)
            return self._json({"ok": True})
        return self._json({"error": "not found"}, 404)

    def do_PUT(self):
        try:
            u = urlparse(self.path)
            body = self._body()
            if u.path == "/api/config":
                root = Path(body.get("path", ".")).expanduser()
                path = config_mod.project_path(root)
                config_mod.save(path, body.get("config") or {})
                return self._json(project_config(str(root)))
            return self._json({"error": "not found"}, 404)
        except Exception as e:  # noqa: BLE001
            return self._json({"error": str(e)}, 500)


def serve(path: Path, host: str = "127.0.0.1", port: int = 7878, open_browser: bool = False,
          checks_dir: Path = DEFAULT_CHECKS) -> int:
    home()
    add_project(path)
    Handler.checks_dir = checks_dir
    Handler.server_version_flag = _version()
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}/"
    print(f"AIVitals 平台已启动 → {url}")
    print(f"  项目：{path.expanduser().resolve()}")
    print(f"  数据：{home()}（配置在各自项目的 .aivitals/config.json）")
    print("  Ctrl+C 退出")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()
    return 0


def _version() -> str:
    from . import __version__
    return __version__
