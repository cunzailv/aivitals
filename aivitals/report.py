"""输出：JSON / Markdown / SARIF / 单文件 HTML。"""
from __future__ import annotations

import html as _html
import json
from typing import Any

from .model import AuditResult, Evidence, Finding

SEV_TO_SARIF = {"P0": "error", "P1": "warning", "P2": "note", "P3": "note"}
SEV_LABEL = {"P0": "P0 · 必须修", "P1": "P1 · 应尽快修", "P2": "P2 · 可排期", "P3": "P3 · 建议"}
SEV_COLOR = {"P0": "#d92d20", "P1": "#dc6803", "P2": "#475467", "P3": "#667085"}


def _ev_text(e: Evidence) -> str:
    if e.line <= 0:
        return e.snippet or e.file
    return f"`{e.file}:{e.line}` — {e.snippet}"


def summary(r: AuditResult) -> dict[str, Any]:
    baseline = [f for f in r.suppressed if not f.inline_ignore]
    inline = [f for f in r.suppressed if f.inline_ignore]
    allf = list(r.findings) + baseline
    p0 = sum(1 for f in allf if f.severity == "P0")
    p1 = sum(1 for f in allf if f.severity == "P1")
    checked = [l for l in r.layers if l.status != "unchecked"]
    return {
        "p0": p0,
        "p1": p1,
        "p2": sum(1 for f in allf if f.severity == "P2"),
        "p3": sum(1 for f in allf if f.severity == "P3"),
        "baseline_suppressed": len(baseline),
        "inline_ignored": len(inline),
        "layers_checked": len(checked),
        "layers_total": 17,
        "coverage": round(len(checked) / 17, 2),
        "covered_languages": r.profile.covered_languages,
        "uncovered_languages": r.profile.uncovered_languages,
        "overall": ("critical_gaps" if p0 else
                    ("weak" if p1 else
                     ("unsupported_language" if (r.profile.uncovered_languages and not checked) else
                      ("adequate" if len(checked) >= 10 else "insufficient_coverage")))),
        "exit_level": (2 if p0 else (1 if p1 else 0)),
    }


def to_json(r: AuditResult, score: dict[str, Any] | None = None) -> dict[str, Any]:
    from . import score as score_mod
    return {
        "schema_version": "1.0",
        "tool": {"name": "aivitals", "version": r.version},
        "generated_at": r.generated_at,
        "disclaimer": "架构体征不等于安全审计，不能替代渗透测试；claim 结论仅表示未找到证据或与实现矛盾。",
        "summary": summary(r),
        "score": score if score is not None else score_mod.compute(r),
        "profile": r.profile.to_dict(),
        "layers": [l.__dict__ for l in r.layers],
        "findings": [f.to_dict() for f in r.findings],
        "suppressed": [f.to_dict() for f in r.suppressed],
        "skipped": r.skipped,
    }


def to_sarif(r: AuditResult) -> dict[str, Any]:
    rules = []
    for f in sorted({f.check_id: f for f in r.findings}.values(), key=lambda x: x.check_id):
        rules.append({
            "id": f.check_id,
            "name": f.title.replace(" ", "_"),
            "shortDescription": {"text": f.title},
            "fullDescription": {"text": f.impact or f.title},
            "help": {"text": f.fix or "见规则库", "markdown": f.fix or "见规则库"},
            "properties": {"severity": f.severity, "layer": f.layer, "kind": f.kind, "tags": ["ai-architecture", f"L{f.layer}"]},
        })
    results = []
    for f in r.findings:
        locs = []
        for e in f.evidence:
            if e.line > 0 and not e.file.startswith("<"):
                locs.append({"physicalLocation": {
                    "artifactLocation": {"uri": e.file},
                    "region": {"startLine": e.line, "snippet": {"text": e.snippet}},
                }})
        item: dict[str, Any] = {
            "ruleId": f.check_id,
            "level": SEV_TO_SARIF.get(f.severity, "note"),
            "message": {"text": f"{f.title}｜{f.impact}" if f.impact else f.title},
            "properties": {"severity": f.severity, "confidence": f.confidence, "layer": f.layer},
        }
        if locs:
            item["locations"] = locs
        results.append(item)
    return {
        "version": "2.1.0",
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "runs": [{
            "tool": {"driver": {
                "name": "aivitals", "version": r.version, "informationUri": "https://github.com/cunzailv/aivitals",
                "rules": rules,
            }},
            "results": results,
        }],
    }


def to_markdown(r: AuditResult, score: dict[str, Any] | None = None, max_p1: int = 10, per_layer: int = 3) -> str:
    from . import score as score_mod
    sc = score if score is not None else score_mod.compute(r)
    s = summary(r)
    p = r.profile
    lines = [
        "# AI 项目体征报告",
        "",
        f"**仓库** `{p.root}`",
        "",
        f"| 健康分 | 等级 | 项目类型 | 成熟度档位 | 主语言 | 文件数 | 代码行 |",
        f"|---|---|---|---|---|---|---|",
        f"| **{sc['total']}** | **{sc['grade']}** | {p.repo_type} | {p.maturity} | {', '.join(list(p.languages)[:3]) or '-'} | {p.file_count} | {p.loc} |",
        "",
        f"**结论**：P0 {s['p0']} 条，P1 {s['p1']} 条；已检查 {s['layers_checked']} 层（共 17 层），总体 `{s['overall']}`。",
        "",
        "| 维度 | 分数 | P0 | P1 |",
        "|---|---|---|---|",
    ]
    for d in sc["dimensions"]:
        lines.append(f"| {d['name']} | {d['score'] if d['measured'] else '未测'} | {d['counts']['P0']} | {d['counts']['P1']} |")
    lines += [
        "",
        f"> 评分口径：{sc['method']}",
        "> 架构体征不等于安全审计；claim 结论仅表示「未找到证据」或「与实现矛盾」。",
        "",
    ]
    if sc.get("actions"):
        lines += ["## 先修这几条", ""]
        for i, a in enumerate(sc["actions"][:5], 1):
            loc = a["evidence"][0] if a["evidence"] else {}
            where = f" `{loc.get('file')}:{loc.get('line')}`" if loc.get("line") else ""
            lines.append(f"{i}. **[{a['severity']}] {a['title']}**（`{a['check_id']}`）{where}")
            if a.get("fix"):
                lines.append(f"   - 修法：{a['fix']}")
        lines.append("")
    inline = [f for f in r.suppressed if f.inline_ignore]
    if inline:
        lines.append(f"> 另有 {len(inline)} 处在代码里注明了「设计如此」（`aivitals: ignore` 行内注记），不计入评分。")
    baseline = [f for f in r.suppressed if not f.inline_ignore]
    if baseline:
        lines.append(f"> 基线已抑制 {len(baseline)} 条既有问题（不计入下方新增列表，但仍计入总分）。")
        lines.append("")
    unchecked = [l for l in r.layers if l.status == "unchecked"]
    gate_skips = [x for x in r.skipped if "档位" in x["reason"]]
    locs = []
    if unchecked:
        locs.append("- 未覆盖层：" + "、".join(f"L{l.layer} {l.name}" for l in unchecked))
    if gate_skips:
        gs = sorted({int(x["check_id"][1:3]) for x in gate_skips if x["check_id"][1:3].isdigit()})
        locs.append("- 因档位门槛未执行：" + "、".join(f"L{g}" for g in gs) + f"（当前档位 {p.maturity}）")
    if p.uncovered_languages:
        locs.append("- 检测器语言覆盖：" + ("、".join(p.covered_languages) or "无") + "；本仓库存在 " + "、".join(p.uncovered_languages) + "，相关代码未纳入检测")
    if locs:
        lines += ["## 覆盖与局限", ""] + locs + [""]
    if not r.findings:
        lines += ["## 结论详情", "", "本次未发现 P0/P1 级架构缺陷。", ""]
    for sev in ("P0", "P1", "P2", "P3"):
        group = [f for f in r.findings if f.severity == sev]
        if not group:
            continue
        shown, total = group, len(group)
        if sev == "P1":
            shown = group[:max_p1]
        kept, per = [], {}
        for f in shown:
            per[f.layer] = per.get(f.layer, 0) + 1
            if per[f.layer] <= per_layer:
                kept.append(f)
        lines += [f"## {SEV_LABEL[sev]}（{total} 条）", ""]
        for f in kept:
            layer = next((l.name for l in r.layers if l.layer == f.layer), f"L{f.layer}")
            lines += [f"### {f.title}", "", f"`{f.check_id}` · L{f.layer} {layer} · {f.kind} · 置信度 {f.confidence}", ""]
            if f.impact:
                lines += [f"**影响**：{f.impact}", ""]
            lines += ["**证据**：", ""]
            for e in f.evidence[:3]:
                lines += [f"- {_ev_text(e)}"]
            lines += [""]
            if f.fix:
                lines += [f"**修法**：{f.fix}", ""]
            if f.derived_from:
                lines += [f"<sub>来源 {f.derived_from}</sub>", ""]
        if len(kept) < total:
            lines += [f"> 本段折叠了 {total - len(kept)} 条（单层最多 {per_layer} 条），完整清单见 `report.json`。", ""]
    if r.layers:
        lines += ["## 层状态", "", "| 层 | 名称 | 状态 | 结论数 |", "|---|---|---|---|"]
        for l in r.layers:
            lines += [f"| L{l.layer} | {l.name} | {l.status} | {l.findings} |"]
        lines += [""]
    if r.skipped:
        lines += ["## 未执行的检查", "", "| 规则 | 原因 |", "|---|---|"]
        for s2 in r.skipped[:20]:
            lines += [f"| {s2['check_id']} | {s2['reason']} |"]
        if len(r.skipped) > 20:
            lines += [f"| … | 另有 {len(r.skipped) - 20} 条 |"]
        lines += [""]
    lines += ["---", f"生成于 {r.generated_at} · aivitals v{r.version}"]
    return "\n".join(lines)


def _score_ring(total: float, grade: str) -> str:
    color = "#12b76a" if total >= 80 else ("#f79009" if total >= 60 else "#d92d20")
    dash = max(0.0, min(100.0, total)) * 2.64
    return (
        f'<div class="ring"><svg viewBox="0 0 100 100" width="132" height="132">'
        f'<circle cx="50" cy="50" r="42" fill="none" stroke="#eef0f3" stroke-width="12"/>'
        f'<circle cx="50" cy="50" r="42" fill="none" stroke="{color}" stroke-width="12" stroke-linecap="round" '
        f'stroke-dasharray="{dash:.1f} 264" transform="rotate(-90 50 50)"/>'
        f'<text x="50" y="47" text-anchor="middle" font-size="26" font-weight="700" fill="#101828">{total:.0f}</text>'
        f'<text x="50" y="66" text-anchor="middle" font-size="12" fill="#667085">等级 {grade}</text>'
        f'</svg></div>'
    )


def to_html(r: AuditResult, score: dict[str, Any] | None = None) -> str:
    from . import score as score_mod
    sc = score if score is not None else score_mod.compute(r)
    s = summary(r)
    p = r.profile

    dims = "".join(
        f'<div class="dim"><div class="dimhead"><span>{_html.escape(d["name"])}</span>'
        f'<b>{d["score"] if d["measured"] else "—"}</b></div>'
        f'<div class="bar"><i style="width:{d["score"] or 0:.0f}%;background:{("#12b76a" if (d["score"] or 0) >= 80 else "#f79009" if (d["score"] or 0) >= 60 else "#d92d20")}"></i></div>'
        f'<div class="dimmeta">{len(d["layers_checked"])}/{len(d["layers"])} 层已测 · P0 {d["counts"]["P0"]} · P1 {d["counts"]["P1"]}</div></div>'
        for d in sc["dimensions"])

    cards = []
    for f in r.findings:
        ev = "".join(
            f'<div class="ev"><code>{_html.escape(e.file)}:{e.line}</code>'
            f'<span>{_html.escape(e.snippet)}</span></div>' for e in f.evidence[:3])
        cards.append(
            f'<article class="finding" data-sev="{f.severity}" data-text="{_html.escape((f.title + " " + f.check_id + " " + f.fix).lower())}">'
            f'<header><span class="pill sev-{f.severity}">{f.severity}</span>'
            f'<span class="cid">{_html.escape(f.check_id)}</span>'
            f'<span class="layer">L{f.layer}</span><span class="conf">置信度 {f.confidence}</span></header>'
            f'<h3>{_html.escape(f.title)}</h3>'
            f'{f"<p class=impact>{_html.escape(f.impact)}</p>" if f.impact else ""}'
            f'<div class="evs">{ev}</div>'
            f'{f"<p class=fix><b>修法</b> {_html.escape(f.fix)}</p>" if f.fix else ""}'
            f'</article>')

    layers_rows = "".join(
        f'<tr><td>L{l.layer}</td><td>{_html.escape(l.name)}</td>'
        f'<td><span class="st st-{l.status}">{l.status}</span></td><td>{l.findings}</td></tr>'
        for l in r.layers)

    actions = "".join(
        f'<li><span class="pill sev-{a["severity"]}">{a["severity"]}</span>'
        f'<b>{_html.escape(a["title"])}</b>'
        f'<code>{_html.escape(a["check_id"])}</code>'
        f'{f"<em>{_html.escape(a["fix"])}</em>" if a.get("fix") else ""}</li>'
        for a in sc.get("actions", [])[:6])

    return f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI 项目体征报告 · {_html.escape(p.root)}</title>
<style>
*{{box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif;background:#f5f6f8;color:#101828;margin:0;padding:32px 20px 60px}}
.wrap{{max-width:1040px;margin:0 auto}}
.top{{display:flex;gap:28px;align-items:center;background:#fff;border:1px solid #e4e7ec;border-radius:16px;padding:24px 28px;box-shadow:0 1px 2px rgba(16,24,40,.04)}}
.top h1{{font-size:22px;margin:0 0 6px}}
.meta{{color:#667085;font-size:13px;line-height:1.7}}
.kpis{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:16px 0}}
.kpi{{background:#fff;border:1px solid #e4e7ec;border-radius:12px;padding:14px 16px}}
.kpi b{{display:block;font-size:24px;line-height:1.2}}.kpi span{{font-size:12px;color:#667085}}
.panel{{background:#fff;border:1px solid #e4e7ec;border-radius:16px;padding:22px 24px;margin:16px 0}}
h2{{font-size:15px;margin:0 0 16px;letter-spacing:.2px}}
.dims{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px}}
.dimhead{{display:flex;justify-content:space-between;font-size:13px;color:#344054}}
.dimhead b{{font-size:15px;color:#101828}}
.bar{{height:7px;background:#eef0f3;border-radius:99px;margin:8px 0 6px;overflow:hidden}}
.bar i{{display:block;height:100%;border-radius:99px}}
.dimmeta{{font-size:11px;color:#98a2b3}}
.actions{{list-style:none;margin:0;padding:0}}
.actions li{{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;padding:10px 0;border-bottom:1px dashed #eaecf0;font-size:14px}}
.actions li:last-child{{border:0}}.actions em{{color:#667085;font-style:normal;font-size:13px}}
.pill{{font-size:11px;font-weight:700;padding:2px 7px;border-radius:6px}}
.sev-P0{{background:#fee4e2;color:#b42318}}.sev-P1{{background:#fef0c7;color:#b54708}}
.sev-P2{{background:#eaecf0;color:#475467}}.sev-P3{{background:#f2f4f7;color:#667085}}
.toolbar{{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}}
.toolbar input{{flex:1;min-width:200px;padding:8px 12px;border:1px solid #d0d5dd;border-radius:8px;font-size:13px}}
.chip{{border:1px solid #d0d5dd;background:#fff;border-radius:99px;padding:6px 12px;font-size:12px;cursor:pointer}}
.chip.on{{background:#101828;color:#fff;border-color:#101828}}
.finding{{border:1px solid #eaecf0;border-radius:12px;padding:16px 18px;margin:10px 0}}
.finding header{{display:flex;gap:8px;align-items:center;font-size:12px;color:#667085}}
.finding h3{{font-size:15px;margin:8px 0 6px}}
.impact{{font-size:13px;color:#475467;margin:4px 0}}
.evs{{background:#f9fafb;border-radius:8px;padding:8px 10px;margin:8px 0}}
.ev{{font-size:12px;color:#344054;display:flex;gap:8px;padding:2px 0}}
.ev code{{color:#175cd3;white-space:nowrap}}
.fix{{font-size:13px;color:#475467;margin:6px 0 0}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
td,th{{border-bottom:1px solid #eaecf0;padding:7px 8px;text-align:left}}
.st{{font-size:11px;padding:2px 6px;border-radius:5px;background:#f2f4f7;color:#475467}}
.st-missing{{background:#fee4e2;color:#b42318}}.st-weak{{background:#fef0c7;color:#b54708}}
.st-partial{{background:#e0f2fe;color:#026aa2}}.st-present{{background:#d1fadf;color:#027a48}}
.note{{font-size:12px;color:#98a2b3;margin-top:20px;line-height:1.7}}
@media print{{body{{background:#fff;padding:0}}.panel,.top{{box-shadow:none}}}}
</style></head><body><div class="wrap">
<div class="top">{_score_ring(sc['total'], sc['grade'])}
<div><h1>AI 项目体征报告</h1>
<div class="meta">{_html.escape(p.root)}<br>{p.repo_type} · 档位 {p.maturity} · {p.file_count} 文件 / {p.loc} 行 · 已检查 {s['layers_checked']}/17 层</div></div></div>
<div class="kpis">
<div class="kpi"><b style="color:#d92d20">{s['p0']}</b><span>P0 必须修</span></div>
<div class="kpi"><b style="color:#dc6803">{s['p1']}</b><span>P1 应尽快修</span></div>
<div class="kpi"><b>{s['p2']}</b><span>P2 可排期</span></div>
<div class="kpi"><b>{s['coverage']:.0%}</b><span>层覆盖率</span></div></div>
<div class="panel"><h2>五个维度</h2><div class="dims">{dims}</div></div>
<div class="panel"><h2>先修这几条</h2><ul class="actions">{actions or '<li>没有需要立刻处理的问题。</li>'}</ul></div>
<div class="panel"><h2>全部结论（{len(r.findings)} 条）</h2>
<div class="toolbar"><input id="q" placeholder="搜索标题、规则号、修法…">
<button class="chip on" data-sev="all">全部</button><button class="chip" data-sev="P0">P0</button>
<button class="chip" data-sev="P1">P1</button><button class="chip" data-sev="P2">P2</button><button class="chip" data-sev="P3">P3</button></div>
<div id="list">{''.join(cards) or '<p style="color:#667085">没有命中任何规则。</p>'}</div></div>
<div class="panel"><h2>17 层状态</h2><table><tr><th>层</th><th>名称</th><th>状态</th><th>结论</th></tr>{layers_rows}</table></div>
<div class="note">评分口径：{_html.escape(sc['method'])}<br>
架构体征不等于安全审计；claim 结论仅表示未找到证据或与实现矛盾。<br>
生成于 {r.generated_at} · aivitals v{r.version}</div>
</div>
<script>
var sev='all';
function apply(){{var q=document.getElementById('q').value.toLowerCase();
document.querySelectorAll('.finding').forEach(function(el){{
var ok=(sev==='all'||el.dataset.sev===sev)&&(!q||el.dataset.text.indexOf(q)>=0);
el.style.display=ok?'':'none';}});}}
document.getElementById('q').addEventListener('input',apply);
document.querySelectorAll('.chip').forEach(function(c){{c.addEventListener('click',function(){{
document.querySelectorAll('.chip').forEach(function(x){{x.classList.remove('on')}});
c.classList.add('on');sev=c.dataset.sev;apply();}});}});
</script>
</body></html>"""
