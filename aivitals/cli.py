"""命令行入口。"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from . import assets, claims as claims_mod, config as config_mod, diff as diff_mod, engine, prompts, report, rules
from . import score as score_mod

VERSION = "1.0.0"
ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).resolve().parent / "data"
DEFAULT_CHECKS = DATA / "checks"


def layer_names() -> dict[int, str]:
    return engine.layer_names(DATA / "architecture.json")


def _ingest(target: str) -> tuple[Path, tempfile.TemporaryDirectory | None]:
    if target.startswith("http://") or target.startswith("https://"):
        tmp = tempfile.TemporaryDirectory(prefix="aivitals-")
        ok = True
        try:
            import subprocess
            subprocess.run(["git", "clone", "--depth", "1", target, f"{tmp.name}/repo"],
                           check=True, capture_output=True, timeout=180)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as e:
            ok = False
            raise SystemExit(f"clone 失败：{e}\n提示：可先本地 clone，再用路径扫描。")
        finally:
            if not ok:
                tmp.cleanup()
        return Path(tmp.name) / "repo", tmp
    p = Path(target).expanduser()
    if not p.exists():
        raise SystemExit(f"路径不存在：{p}")
    return p, None


def _load_config(root: Path | None, explicit: str | None) -> config_mod.Config:
    cfg = config_mod.load(root, Path(explicit) if explicit else None)
    for w in cfg.warnings:
        print(f"[config] {w}", file=sys.stderr)
    return cfg


def _print_result(outcome: engine.ScanOutcome) -> None:
    result, sc = outcome.result, outcome.score
    p = result.profile
    s = report.summary(result)
    print(f"AIVitals · {p.root}")
    print(f"  类型 {p.repo_type} / 档位 {p.maturity} / {p.file_count} 文件 / {p.loc} 行")
    print(f"  {score_mod.describe(sc)} · P0 {s['p0']} · P1 {s['p1']} · 已检查 {s['layers_checked']}/17 层")
    for d in sc["dimensions"]:
        print(f"    {d['name']:<8} {d['score'] if d['measured'] else '未测':>6}  P0 {d['counts']['P0']} · P1 {d['counts']['P1']}")
    for f in result.findings[:5]:
        ev = f.evidence[0] if f.evidence else None
        where = f"  {ev.file}:{ev.line}" if ev and ev.line else ""
        print(f"  [{f.severity}] {f.title}  ({f.check_id}){where}")
    if len(result.findings) > 5:
        print(f"  … 另有 {len(result.findings) - 5} 条")
    if outcome.baseline_note:
        print(f"  {outcome.baseline_note}")
    if outcome.written:
        print("  输出：" + ", ".join(str(p) for p in outcome.written))


def cmd_scan(args: argparse.Namespace) -> int:
    root, tmp = _ingest(args.target)
    try:
        cfg = _load_config(root, args.config)
        docs = args.doc if args.doc is not None else list(cfg.get("docs") or [])
        previous = None
        if args.diff:
            previous = json.loads(Path(args.diff).expanduser().read_text(encoding="utf-8"))
        outcome = engine.scan(
            root=root, checks_dir=Path(args.checks), config=cfg, data_dir=DATA,
            docs=docs, maturity=args.maturity, baseline=args.baseline,
            update_baseline=args.update_baseline,
            formats=[f.strip().lower() for f in args.format.split(",") if f.strip()],
            outdir=Path(args.out).expanduser(), previous=previous,
        )
        _print_result(outcome)
        if outcome.rule_errors:
            for e in outcome.rule_errors:
                print(f"[rules] {e}", file=sys.stderr)
        fail_on = args.fail_on or cfg.get("fail_on")
        if fail_on:
            order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
            hits = [f for f in outcome.result.findings if order[f.severity] <= order[fail_on]]
            if hits:
                return 2 if fail_on == "P0" else 1
        return 0
    finally:
        if tmp is not None:
            tmp.cleanup()


def cmd_claims(args: argparse.Namespace) -> int:
    root = Path(args.target).expanduser()
    if not root.exists():
        raise SystemExit(f"路径不存在：{root}")
    docs = []
    for raw in args.doc:
        p = Path(raw) if Path(raw).is_absolute() else root / raw
        if p.exists():
            docs.append(p)
        else:
            print(f"[skip] 文档不存在：{p}", file=sys.stderr)
    if not docs:
        raise SystemExit("没有可用文档（默认找 README.md）")

    from . import claims as cm, profile as prof
    profile_obj, files = prof.build(root)
    preds, perrs = cm.load_predicates(Path(args.predicates))
    for e in perrs:
        print(f"[claims] {e}", file=sys.stderr)
    if not preds:
        raise SystemExit("谓词库为空")

    results = []
    for doc in docs:
        results.extend(cm.run(root, doc, files, profile_obj, preds))

    outdir = Path(args.out).expanduser()
    outdir.mkdir(parents=True, exist_ok=True)
    body = "\n".join(cm.to_markdown([r for r in results], d) for d in docs)
    (outdir / "claims.md").write_text("# 声明校验报告\n\n" + body, encoding="utf-8")
    (outdir / "claims.json").write_text(json.dumps({
        "documents": [str(d) for d in docs],
        "results": [r.to_dict() for r in results],
        "disclaimer": "未找到证据不等于没有实现；矛盾仅表示当前代码与声明不一致。",
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    counts = {v: sum(1 for r in results if r.verdict == v) for v in cm.VERDICTS}
    print(f"AIVitals claims · {root}")
    print(f"  文档 {len(docs)} 份 · 声明 {len(results)} 条 · 矛盾 {counts['contradicted']} · 部分 {counts['partial']} · 已证实 {counts['confirmed']} · 未证 {counts['unsupported']}")
    for r in results:
        print(f"  [{r.verdict:<12}] {r.claim.text[:46]}")
    print(f"  输出：{outdir/'claims.md'}, {outdir/'claims.json'}")
    return 2 if counts["contradicted"] else 0


def cmd_diff(args: argparse.Namespace) -> int:
    before = json.loads(Path(args.before).expanduser().read_text(encoding="utf-8"))
    after = json.loads(Path(args.after).expanduser().read_text(encoding="utf-8"))
    d = diff_mod.compare(before, after)
    if args.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
    else:
        print(diff_mod.to_markdown(d))
        if d["delta"] is not None:
            print(f"\n结论：{d['verdict']}（{d['before']['total']} → {d['after']['total']}）")
    return 0 if (d["delta"] or 0) >= 0 else 1


def cmd_checks(args: argparse.Namespace) -> int:
    cfg = _load_config(None, args.config)
    checks, errs = engine.load_checks(Path(args.checks), None, list(cfg.get("extra_checks") or []))
    for e in errs:
        print(f"[err] {e}", file=sys.stderr)
    print(f"{len(checks)} 条规则（覆盖 {len({c.layer for c in checks})}/17 层）")
    for c in checks:
        flag = "off" if cfg.ignored_rule(c.id) else "on "
        print(f"  {c.id:<14} L{c.layer:<2} {c.severity:<2} {c.kind:<17} gate={c.maturity_gate:<12} {flag} {c.title}")
    return 1 if errs else 0


def cmd_eval(args: argparse.Namespace) -> int:
    from . import evaluation

    summary, errs, ok = evaluation.run_all(Path(args.fixtures), Path(args.checks), args.min_recall)
    for e in errs:
        print(f"[rules] {e}", file=sys.stderr)
    if args.verbose:
        for row in summary["cases"]:
            if row["missed"]:
                print(f"  {row['case']} 漏报: {row['missed']}")
            if row["extra"]:
                print(f"  {row['case']} 额外: {row['extra']}")
    print(f"{'样例':<28}{'期望':>5}{'命中':>5}{'召回':>8}{'误报':>6}{'档位(期望/实际)':>18}")
    for row in summary["cases"]:
        gate = f"{row['maturity_expected']}/{row['maturity_actual']}"
        print(f"{row['case']:<28}{row['expect']:>5}{row['hit']:>5}{row['recall']:>8.2f}{row['false_positive']:>6}{gate:>18}")
    print(f"\n汇总 recall={summary['recall']:.3f}  false_positive={summary['false_positive']}"
          f"（对照 {summary['forbid_total']} 条禁止项）")
    print("门禁：" + ("PASS" if ok else "FAIL") + f"（recall≥{args.min_recall} 且 误报=0）")
    return 0 if ok else 1


def cmd_serve(args: argparse.Namespace) -> int:
    from . import server
    return server.serve(Path(args.path).expanduser(), host=args.host, port=args.port,
                        open_browser=args.open, checks_dir=Path(args.checks))


def cmd_config(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser()
    cfg = _load_config(root, args.config)
    if args.init:
        path = config_mod.project_path(root)
        if path.exists() and not args.force:
            print(f"已存在：{path}（加 --force 覆盖）")
            return 1
        config_mod.save(path, cfg.data)
        print(f"已写入 {path}")
        return 0
    print(json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2))
    return 0


def cmd_rules_new(args: argparse.Namespace) -> int:
    target = Path(args.at).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"{args.layer}.yaml"
    tpl = f"""yaml_version: 0.2
as_of: '{args.date}'
checks:
- id: {args.id}
  layer: {args.layer_number}
  group: A
  title: {args.title}
  severity: {args.severity}
  kind: defect
  detect:
    all_of:
    - type: regex_any
      globs: ['**/*.py']
      pattern: 'TODO'
  fix: 写清楚怎么改，具体到动作。
  impact: 写清楚不改会发生什么。
  derived_from: {args.derived_from or 'local/1'}
  maturity_gate: {args.gate}
"""
    if path.exists():
        if not args.force:
            print(f"已存在：{path}（加 --force 覆盖）")
            return 1
        tpl = ""
    with path.open("a", encoding="utf-8") as fh:
        fh.write(tpl if tpl else "")
    print(f"已写入 {path}")
    print("下一步：补 pattern / fixture / expected.json，再跑 aivitals eval")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aivitals", description="AI 项目架构体征检查（本地运行，代码不外出）")
    p.add_argument("--version", action="version", version=f"aivitals {VERSION}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="扫描一个仓库")
    s.add_argument("target", help="本地路径或 GitHub URL")
    s.add_argument("--checks", default=str(DEFAULT_CHECKS), help="规则目录")
    s.add_argument("--config", help="额外配置文件（覆盖项目与全局配置）")
    s.add_argument("--maturity", choices=["prototype", "internal", "production", "multi_tenant"], help="覆盖档位判定")
    s.add_argument("--format", default="md,json,html", help="md,json,sarif,html")
    s.add_argument("--out", default="./aivitals-report", help="输出目录")
    s.add_argument("--fail-on", choices=["P0", "P1", "P2", "P3"], help="达到该级别返回非零退出码")
    s.add_argument("--doc", action="append", default=None, help="同时校验声明：相对仓库的文档路径，可多次")
    s.add_argument("--predicates", default=str(DATA / "claims" / "predicates.yaml"))
    s.add_argument("--baseline", help="基线文件：只报基线之外的新增问题")
    s.add_argument("--update-baseline", action="store_true", help="把当前问题写成基线")
    s.add_argument("--diff", help="与上一份 report.json 对比，报告里带新增/修复")
    s.set_defaults(func=cmd_scan)

    cl = sub.add_parser("claims", help="校验文档声明与代码是否一致")
    cl.add_argument("target", help="仓库路径")
    cl.add_argument("--doc", action="append", default=None, help="相对仓库的文档路径，可多次；默认 README.md")
    cl.add_argument("--predicates", default=str(DATA / "claims" / "predicates.yaml"))
    cl.add_argument("--out", default="./aivitals-report")
    cl.set_defaults(func=cmd_claims, doc=["README.md"])

    d = sub.add_parser("diff", help="对比两份 report.json")
    d.add_argument("before")
    d.add_argument("after")
    d.add_argument("--json", action="store_true")
    d.set_defaults(func=cmd_diff)

    c = sub.add_parser("checks", help="列出规则")
    c.add_argument("--checks", default=str(DEFAULT_CHECKS))
    c.add_argument("--config")
    c.set_defaults(func=cmd_checks)

    e = sub.add_parser("eval", help="用标注样例评测规则")
    e.add_argument("--fixtures", default=str(ROOT / "fixtures"))
    e.add_argument("--checks", default=str(DEFAULT_CHECKS))
    e.add_argument("--min-recall", type=float, default=0.8)
    e.add_argument("--verbose", action="store_true")
    e.set_defaults(func=cmd_eval)

    sv = sub.add_parser("serve", help="启动本地平台（浏览器打开体检工作台）")
    sv.add_argument("--path", default=".", help="默认管理的项目目录")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=7878)
    sv.add_argument("--open", action="store_true", help="启动后自动开浏览器")
    sv.add_argument("--checks", default=str(DEFAULT_CHECKS))
    sv.set_defaults(func=cmd_serve)

    cf = sub.add_parser("config", help="查看 / 初始化项目配置")
    cf.add_argument("--root", default=".")
    cf.add_argument("--config")
    cf.add_argument("--init", action="store_true", help="把当前生效配置写入 <root>/.aivitals/config.json")
    cf.add_argument("--force", action="store_true")
    cf.set_defaults(func=cmd_config)

    rn = sub.add_parser("rule", help="规则脚手架")
    rsub = rn.add_subparsers(dest="action", required=True)
    rnew = rsub.add_parser("new", help="生成一条规则骨架")
    rnew.add_argument("--id", required=True)
    rnew.add_argument("--layer", required=True, help="层文件，如 L05")
    rnew.add_argument("--layer-number", type=int, required=True)
    rnew.add_argument("--title", required=True)
    rnew.add_argument("--severity", default="P1", choices=["P0", "P1", "P2", "P3"])
    rnew.add_argument("--gate", default="internal", choices=["prototype", "internal", "production", "multi_tenant"])
    rnew.add_argument("--derived-from", default="")
    rnew.add_argument("--at", default=".aivitals/rules")
    rnew.add_argument("--date", default="2026-12-04")
    rnew.add_argument("--force", action="store_true")
    rnew.set_defaults(func=cmd_rules_new)

    m = sub.add_parser("mcp", help="以 MCP Server 方式运行（stdio）")
    m.add_argument("--checks", default=str(DEFAULT_CHECKS))
    m.set_defaults(func=cmd_mcp)

    ing = sub.add_parser("ingest", help="把资料抽成候选规则（人工晋升后才生效）")
    ing.add_argument("--source", required=True, help="md / txt / html / docx / pdf 文件")
    ing.add_argument("--id", required=True, help="语料 id，如 geo-2026")
    ing.add_argument("--draft-dir", default=str(DEFAULT_CHECKS / "_draft"), help="候选输出目录")
    ing.add_argument("--no-source", action="store_true", help="只出候选，不存原文")
    ing.set_defaults(func=cmd_ingest)

    pr = sub.add_parser("prompt", help="打印可直接粘给 AI 的提示词")
    pr.add_argument("--for", dest="kind", default="audit", choices=["audit", "claims", "fix", "ci", "platform"],
                    help="场景：体检 / 声明对正 / 逐条修复 / CI 接入 / 平台")
    pr.add_argument("--lang", default="zh", choices=["zh", "en"])
    pr.add_argument("--copy", action="store_true", help="同时复制到剪贴板（macOS）")
    pr.set_defaults(func=cmd_prompt)

    for kind, label in (("agent", "agents"), ("skill", "skills")):
        grp = sub.add_parser(kind, help=f"{label} 资产")
        grp.set_defaults(kind=label)
        gsub = grp.add_subparsers(dest="action", required=True)
        gsub.add_parser("list", help="列出").set_defaults(func=cmd_asset_list)
        gshow = gsub.add_parser("show", help="查看全文")
        gshow.add_argument("name")
        gshow.set_defaults(func=cmd_asset_show)

    w = sub.add_parser("workflow", help="工作流")
    wsub = w.add_subparsers(dest="action", required=True)
    wsub.add_parser("list", help="列出工作流").set_defaults(func=cmd_workflow_list)
    wrun = wsub.add_parser("run", help="执行一条工作流")
    wrun.add_argument("name")
    wrun.add_argument("--path", default=".")
    wrun.add_argument("--checks", default=str(DEFAULT_CHECKS))
    wrun.set_defaults(func=cmd_workflow_run)

    ex = sub.add_parser("export", help="把智能体/技能/工作流铺到项目里")
    ex.add_argument("--kind", choices=["agents", "skills", "workflows", "all"], default="all")
    ex.add_argument("--to", default=None, help="目标目录；不给则用 .claude/agents 等默认位置")
    ex.add_argument("--root", default=".")
    ex.set_defaults(func=cmd_export)
    return p


def cmd_ingest(args: argparse.Namespace) -> int:
    from . import ingest as ingest_mod
    source = Path(args.source).expanduser()
    if not source.exists():
        raise SystemExit(f"资料不存在：{source}")
    info = ingest_mod.ingest(source, args.id, ROOT, Path(args.draft_dir).expanduser(),
                              keep_source=not args.no_source)
    print(f"AIVitals ingest · {args.id}")
    print(f"  {info['chars']} 字 · {info['sections']} 节 · {info['candidates']} 条候选")
    if info["by_layer"]:
        layers = " · ".join(f"L{k}:{v}" for k, v in info["by_layer"].items() if k)
        print(f"  层分布：{layers or '未识别'}")
    print(f"  候选：{info['draft']}")
    if info["source_dir"]:
        print(f"  原文：{info['source_dir']}（私有，未进公开仓库）")
    print("  下一步：挑候选 → 补 detect/impact/fix/derived_from → 加 fixture → aivitals eval")
    return 0


def cmd_asset_list(args: argparse.Namespace) -> int:
    rows = assets.items(DATA, args.kind)
    print(f"{len(rows)} 个 {args.kind}")
    for it in rows:
        print(f"  {it['name']:<22} {it['description'][:64]}")
    return 0


def cmd_asset_show(args: argparse.Namespace) -> int:
    try:
        print(assets.show(DATA, args.kind, args.name))
    except KeyError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


def cmd_workflow_list(args: argparse.Namespace) -> int:
    from . import workflow as wf_mod
    rows = wf_mod.load_all(DATA / "workflows")
    print(f"{len(rows)} 条工作流")
    for wf in rows:
        steps = len(wf.get("steps") or [])
        print(f"  {wf['name']:<12} {steps} 步 · {wf.get('description', '')[:56]}")
    return 0


def cmd_workflow_run(args: argparse.Namespace) -> int:
    from . import workflow as wf_mod
    wf = wf_mod.find(DATA / "workflows", args.name)
    if not wf:
        print(f"没有工作流：{args.name}", file=sys.stderr)
        return 1
    root = Path(args.path).expanduser().resolve()
    if not root.exists():
        print(f"路径不存在：{root}", file=sys.stderr)
        return 1
    return wf_mod.run(wf, root, Path(args.checks))


def cmd_export(args: argparse.Namespace) -> int:
    kinds = assets.KINDS if args.kind == "all" else (args.kind,)
    root = Path(args.root).expanduser()
    for kind in kinds:
        dest = (Path(args.to).expanduser() / kind) if args.to else (root / assets.DEFAULT_DEST[kind])
        written = assets.export(DATA, kind, dest)
        print(f"{kind} → {dest}（{len(written)} 个文件）")
        for p in written:
            print(f"  {p}")
    return 0


def cmd_prompt(args: argparse.Namespace) -> int:
    text = prompts.render(args.kind, args.lang, VERSION)
    print(text)
    if args.copy:
        try:
            import subprocess
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
            print("\n[已复制到剪贴板]", file=sys.stderr)
        except (OSError, subprocess.CalledProcessError):
            print("[复制失败：请手动选中上面的文本]", file=sys.stderr)
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import serve
    return serve(Path(args.checks))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
