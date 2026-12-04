"""扫描编排：CLI 与平台共用同一条管道。

顺序固定：读配置 → 装规则 → 画像 → 逐条检测 → 声明对正 → 基线 → 评分 → 写报告。
平台和命令行都走这里，避免「网页看到的」和「终端看到的」不是同一份结果。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import claims as claims_mod, config as config_mod, detect, profile as prof, report, rules, score as score_mod
from .model import AuditResult


@dataclass
class ScanOutcome:
    result: AuditResult
    score: dict[str, Any]
    written: list[Path] = field(default_factory=list)
    claim_pairs: list[tuple[Path, list]] = field(default_factory=list)
    baseline_note: str = ""
    rule_errors: list[str] = field(default_factory=list)
    config_sources: list[str] = field(default_factory=list)


def load_checks(checks_dir: Path, root: Path | None = None, extra: list[str] | None = None):
    checks, errors = rules.load(Path(checks_dir))
    for raw in extra or []:
        extra_dir = Path(raw) if Path(raw).is_absolute() else (Path(root or ".") / raw)
        more, errs = rules.load(extra_dir)
        checks.extend(more)
        errors.extend(errs)
    return checks, errors


def layer_names(corpus: Path) -> dict[int, str]:
    try:
        data = json.loads(Path(corpus).read_text(encoding="utf-8"))
        return {int(l["id"]): l["name"] for l in data.get("LAYERS", [])}
    except (OSError, ValueError, KeyError):
        return {}


def _fingerprint(f) -> str:
    ev = f.evidence[0] if f.evidence else None
    return f"{f.check_id}|{ev.file if ev else ''}|{ev.line if ev else 0}"


def scan(
    root: Path,
    checks_dir: Path,
    config: config_mod.Config,
    data_dir: Path,
    docs: list[str] | None = None,
    maturity: str | None = None,
    baseline: str | None = None,
    update_baseline: bool = False,
    formats: list[str] | None = None,
    outdir: Path | None = None,
    previous: dict[str, Any] | None = None,
) -> ScanOutcome:
    root = Path(root).expanduser().resolve()
    checks, errors = load_checks(checks_dir, root, list(config.get("extra_checks") or []))
    if not checks:
        raise ValueError("没有可用规则")
    prof_obj, files = prof.build(root, rules.languages_covered(checks))
    mat = maturity or config.maturity
    if mat:
        prof_obj.maturity = mat

    result = detect.run_checks(prof_obj, files, checks, layer_names(data_dir / "architecture.json"), config=config)

    claim_pairs: list[tuple[Path, list]] = []
    for raw in docs if docs is not None else list(config.get("docs") or []):
        p = Path(raw) if Path(raw).is_absolute() else root / raw
        if not p.exists():
            continue
        preds, _perrs = claims_mod.load_predicates(data_dir / "claims" / "predicates.yaml")
        rs = claims_mod.run(root, p, files, prof_obj, preds)
        claim_pairs.append((p, rs))

    baseline_note = ""
    if baseline:
        bp = Path(baseline).expanduser()
        fps = {_fingerprint(f) for f in result.findings}
        if update_baseline:
            bp.parent.mkdir(parents=True, exist_ok=True)
            bp.write_text(json.dumps({"version": 1, "fingerprints": sorted(fps)}, ensure_ascii=False, indent=1),
                          encoding="utf-8")
            baseline_note = f"基线已写入 {bp}（{len(fps)} 条）"
        else:
            known = set()
            if bp.exists():
                known = set(json.loads(bp.read_text(encoding="utf-8")).get("fingerprints", []))
            result.suppressed.extend([f for f in result.findings if _fingerprint(f) in known])
            result.findings = [f for f in result.findings if _fingerprint(f) not in known]
            baseline_note = f"基线抑制 {len(result.suppressed)} 条既有问题（仅报新增）"

    sc = score_mod.compute(result)

    written: list[Path] = []
    if outdir is not None:
        outdir = Path(outdir).expanduser()
        outdir.mkdir(parents=True, exist_ok=True)
        fmts = formats or list(config.get("formats") or ["md", "json", "html"])
        body = report.to_json(result, sc)
        if claim_pairs:
            body["claims"] = {
                "documents": [str(d) for d, _ in claim_pairs],
                "results": [r.to_dict() for _, rs in claim_pairs for r in rs],
                "disclaimer": "未找到证据不等于没有实现；矛盾仅表示当前代码与声明不一致。",
            }
        if previous is not None:
            from . import diff as diff_mod
            body["diff"] = diff_mod.compare(previous, body)
        if any(f in {"json"} for f in fmts):
            p = outdir / "report.json"
            p.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
            written.append(p)
        if any(f in {"md", "markdown"} for f in fmts):
            p = outdir / "report.md"
            md = report.to_markdown(result, sc)
            if claim_pairs:
                md += "\n\n" + "\n\n".join(claims_mod.to_markdown(rs, d) for d, rs in claim_pairs)
            if previous is not None:
                from . import diff as diff_mod
                md += "\n\n" + diff_mod.to_markdown(diff_mod.compare(previous, body))
            p.write_text(md, encoding="utf-8")
            written.append(p)
        if "sarif" in fmts:
            p = outdir / "report.sarif"
            p.write_text(json.dumps(report.to_sarif(result), ensure_ascii=False, indent=1), encoding="utf-8")
            written.append(p)
        if "html" in fmts:
            p = outdir / "report.html"
            p.write_text(report.to_html(result, sc), encoding="utf-8")
            written.append(p)

    return ScanOutcome(result=result, score=sc, written=written, claim_pairs=claim_pairs,
                       baseline_note=baseline_note, rule_errors=errors,
                       config_sources=list(config.sources))
