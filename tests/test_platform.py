"""平台层：配置覆盖、评分、差异、逐文件检测、HTTP 端点与配置持久化。"""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aivitals import config, diff, engine, report, score  # noqa: E402
from aivitals import server  # noqa: E402

DATA = ROOT / "aivitals" / "data"
CHECKS = DATA / "checks"


def call(base, path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def get_text(base, path):
    with urllib.request.urlopen(base + path, timeout=30) as r:
        return r.read().decode()


class ConfigTest(unittest.TestCase):
    def test_defaults_and_override_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            proj = Path(tmp) / "proj"
            (home).mkdir()
            (proj / ".aivitals").mkdir(parents=True)
            (home / "config.json").write_text(json.dumps({"fail_on": "P1", "ignore_rules": ["A"]}))
            (proj / ".aivitals" / "config.json").write_text(json.dumps({"fail_on": "P0", "ignore_rules": ["B"]}))
            cfg = config.load(proj, None, home)
            self.assertEqual(cfg.get("fail_on"), "P0")
            self.assertEqual(cfg.get("ignore_rules"), ["A", "B"])

    def test_unknown_key_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.json"
            p.write_text(json.dumps({"nope": 1}))
            cfg = config.load(None, p, Path(tmp) / "home")
            self.assertTrue(any("nope" in w for w in cfg.warnings))

    def test_severity_override(self):
        cfg = config.Config()
        cfg.data["severity"] = {"L14-P0-050": "P3"}
        self.assertEqual(cfg.severity_for("L14-P0-050", "P0"), "P3")
        self.assertEqual(cfg.severity_for("L99", "P1"), "P1")


class ScoreTest(unittest.TestCase):
    def _scan(self, fixture):
        cfg = config.Config()
        return engine.scan(ROOT / "fixtures" / fixture, CHECKS, cfg, DATA)

    def test_bad_scores_lower_than_good(self):
        bad = self._scan("py-bad-agent").score
        good = self._scan("good-production-app").score
        self.assertLess(bad["total"], good["total"])
        self.assertIn(bad["grade"], {"D", "E"})
        self.assertIn(good["grade"], {"A", "B", "C"})

    def test_deterministic(self):
        a = self._scan("py-bad-agent").score
        b = self._scan("py-bad-agent").score
        self.assertEqual(a["total"], b["total"])
        self.assertEqual([d["score"] for d in a["dimensions"]], [d["score"] for d in b["dimensions"]])

    def test_every_dimension_explains_itself(self):
        sc = self._scan("py-bad-agent").score
        self.assertTrue(sc["actions"])
        for d in sc["dimensions"]:
            self.assertIn("penalty", d)
            self.assertIn("counts", d)


class DiffTest(unittest.TestCase):
    def test_added_fixed_and_delta(self):
        before = {"score": {"total": 60, "grade": "D"}, "findings": [
            {"check_id": "A", "severity": "P0", "title": "a", "layer": 1, "evidence": [{"file": "x.py", "line": 3}]},
            {"check_id": "B", "severity": "P1", "title": "b", "layer": 2, "evidence": [{"file": "y.py", "line": 4}]},
        ]}
        after = {"score": {"total": 80, "grade": "B"}, "findings": [
            {"check_id": "B", "severity": "P1", "title": "b", "layer": 2, "evidence": [{"file": "y.py", "line": 9}]},
            {"check_id": "C", "severity": "P2", "title": "c", "layer": 3, "evidence": [{"file": "z.py", "line": 1}]},
        ]}
        d = diff.compare(before, after)
        self.assertEqual([x["check_id"] for x in d["fixed"]], ["A"])
        self.assertEqual([x["check_id"] for x in d["added"]], ["C"])
        self.assertEqual(d["delta"], 20)
        self.assertEqual(d["verdict"], "进步")


class ScopedDetectionTest(unittest.TestCase):
    def test_per_file_scope_does_not_hide_offender(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("from openai import OpenAI\nclient.chat.completions.create(model='x')\n")
            (root / "b.py").write_text("client.chat.completions.create(model='x', timeout=30)\n")
            cfg = config.Config()
            cfg.data["maturity"] = "production"
            outcome = engine.scan(root, CHECKS, cfg, DATA, formats=[])
            hits = [f for f in outcome.result.findings if f.check_id == "L02-P1-025"]
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].evidence[0].file, "a.py")

    def test_secret_and_shell_near(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = config.Config()
            cfg.data["maturity"] = "production"
            (root / "settings.py").write_text('api_key = "9f8a7b6c5d4e3f2a1b0c7d6e"\n')
            (root / "tool.py").write_text('import subprocess\ndef run(model_output):\n    return subprocess.run(f"echo {model_output}", shell=True)\n')
            outcome = engine.scan(root, CHECKS, cfg, DATA, formats=[])
            ids = {f.check_id for f in outcome.result.findings}
            self.assertIn("L14-P0-050", ids)
            self.assertIn("L10-P0-044", ids)

    def test_ai_semantic_repo_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "svc.py").write_text(
                "from fastapi import FastAPI\napp=FastAPI()\n"
                "system_prompt='x'\ndef f(prompt, tool_calls, embedding):\n"
                "    return prompt + str(tool_calls) + str(embedding)\n")
            outcome = engine.scan(root, CHECKS, config.Config(), DATA, formats=[])
            self.assertEqual(outcome.result.profile.repo_type, "ai_native_app")
            self.assertTrue(any(s.startswith("semantic:") for s in outcome.result.profile.ai_signals))


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.repo = Path(self.tmp.name) / "repo"
        shutil.copytree(ROOT / "fixtures" / "py-bad-agent", self.repo)
        self.env = mock.patch.dict(os.environ, {"AIVITALS_HOME": str(self.home)})
        self.env.start()
        self.httpd, self.base = self._start()

    def _start(self):
        server.Handler.checks_dir = CHECKS
        server.Handler.server_version_flag = "test"
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.env.stop()
        self.tmp.cleanup()

    def test_ui_and_scan_and_rules(self):
        html = get_text(self.base, "/")
        self.assertIn("AIVITALS", html.upper())
        self.assertIn("运行体检", html)

        call(self.base, "/api/projects", "POST", {"path": str(self.repo)})
        st = call(self.base, "/api/state?path=" + str(self.repo))
        self.assertEqual(len(st["projects"]), 1)

        scanned = call(self.base, "/api/scan", "POST", {"path": str(self.repo)})
        run = scanned["run"]
        self.assertLess(run["score"], 100)
        self.assertGreater(len(run["report"]["findings"]), 10)
        self.assertEqual(run["report"]["score"]["total"], run["score"])

        rules = call(self.base, "/api/rules?path=" + str(self.repo))["rules"]
        self.assertEqual(len(rules), 56)

        # 停用一条 P0 规则 → 配置文件落盘 → 重跑后该规则消失
        cfg = call(self.base, "/api/rules/L14-P0-050", "POST", {"path": str(self.repo), "enabled": False})
        self.assertIn("L14-P0-050", cfg["raw"]["ignore_rules"])
        again = call(self.base, "/api/scan", "POST", {"path": str(self.repo)})["run"]
        self.assertNotIn("L14-P0-050", {f["check_id"] for f in again["report"]["findings"]})

        # 改级别 → 重跑后按新级别出现
        call(self.base, "/api/rules/L14-P1-052", "POST", {"path": str(self.repo), "severity": "P2"})
        third = call(self.base, "/api/scan", "POST", {"path": str(self.repo)})["run"]
        sev = {f["check_id"]: f["severity"] for f in third["report"]["findings"]}
        self.assertEqual(sev.get("L14-P1-052"), "P2")

        # 重启服务后配置仍在（配置在项目里，不在进程里）
        self.httpd.shutdown()
        self.httpd.server_close()
        self.httpd, self.base = self._start()
        cfg2 = call(self.base, "/api/config?path=" + str(self.repo))
        self.assertIn("L14-P0-050", cfg2["raw"]["ignore_rules"])
        self.assertEqual(cfg2["raw"]["severity"].get("L14-P1-052"), "P2")
        self.assertTrue((self.repo / ".aivitals" / "config.json").exists())

        # 报告文件可下载
        md = get_text(self.base, f"/api/runs/{run['run_id']}/file/report.md")
        self.assertIn("AI 项目体征报告", md)
        trend = call(self.base, "/api/trend?path=" + str(self.repo))
        self.assertEqual(len(trend["points"]), 3)


class ReportTest(unittest.TestCase):
    def test_html_contains_score_and_filters(self):
        outcome = engine.scan(ROOT / "fixtures" / "py-bad-agent", CHECKS, config.Config(), DATA)
        html = report.to_html(outcome.result, outcome.score)
        self.assertIn(f"{outcome.score['total']:.0f}", html)
        self.assertIn("data-sev", html)
        self.assertIn("五个维度", html)
        js = report.to_json(outcome.result, outcome.score)
        self.assertEqual(js["schema_version"], "1.0")
        self.assertIn("score", js)


if __name__ == "__main__":
    unittest.main()
