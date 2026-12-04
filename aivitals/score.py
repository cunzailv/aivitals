"""健康分：把「有多少条问题」换成「这个项目现在多少分、哪一维最差」。

分数必须可解释：每一项扣分都能回溯到具体 finding，权重写在代码里，
不训练模型、不引入随机数，同一份代码跑两次结果一样。
"""
from __future__ import annotations

from typing import Any

from .model import AuditResult

DIMENSIONS = [
    {"key": "architecture", "name": "架构完整性", "layers": [1, 2, 5, 6], "weight": 0.24},
    {"key": "knowledge",    "name": "知识与工具", "layers": [7, 8, 9, 10], "weight": 0.20},
    {"key": "safety",       "name": "安全与隔离", "layers": [3, 14, 15], "weight": 0.22},
    {"key": "reliability",  "name": "可靠与可观测", "layers": [4, 11, 12, 13], "weight": 0.20},
    {"key": "delivery",     "name": "交付与成本", "layers": [16, 17], "weight": 0.14},
]
PENALTY = {"P0": 20, "P1": 9, "P2": 3, "P3": 1}
CONF_FACTOR = {"high": 1.0, "medium": 0.7, "low": 0.4}


def grade(total: float) -> str:
    if total >= 90:
        return "A"
    if total >= 80:
        return "B"
    if total >= 70:
        return "C"
    if total >= 60:
        return "D"
    return "E"


def _layer_checked(result: AuditResult) -> set[int]:
    return {l.layer for l in result.layers if l.status != "unchecked"}


def compute(result: AuditResult) -> dict[str, Any]:
    findings = list(result.findings) + [f for f in result.suppressed if not f.inline_ignore]
    checked = _layer_checked(result)

    dims: list[dict[str, Any]] = []
    weighted, weight_used = 0.0, 0.0
    for d in DIMENSIONS:
        mine = [f for f in findings if f.layer in d["layers"]]
        seen_layers = [l for l in d["layers"] if l in checked]
        measured = bool(seen_layers)
        penalty = 0.0
        for f in mine:
            base = PENALTY.get(f.severity, 1)
            penalty += base * CONF_FACTOR.get(f.confidence, 1.0)
        # 单维最多扣到 0 分，避免一个删库级问题把整维打成负数
        value = max(0.0, 100.0 - penalty)
        counts = {s: sum(1 for f in mine if f.severity == s) for s in ("P0", "P1", "P2", "P3")}
        dims.append({
            "key": d["key"],
            "name": d["name"],
            "weight": d["weight"],
            "score": round(value, 1) if measured else None,
            "measured": measured,
            "layers": d["layers"],
            "layers_checked": seen_layers,
            "counts": counts,
            "penalty": round(penalty, 1),
        })
        if measured:
            weighted += value * d["weight"]
            weight_used += d["weight"]

    total = round(weighted / weight_used, 1) if weight_used else 0.0
    worst = sorted([d for d in dims if d["measured"]], key=lambda x: x["score"])[:2]
    actions = []
    order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    for f in sorted(findings, key=lambda x: (order[x.severity], x.layer))[:7]:
        actions.append({
            "check_id": f.check_id,
            "title": f.title,
            "severity": f.severity,
            "layer": f.layer,
            "fix": f.fix,
            "impact": f.impact,
            "evidence": [{"file": e.file, "line": e.line} for e in f.evidence[:1]],
        })
    return {
        "total": total,
        "grade": grade(total),
        "dimensions": dims,
        "weakest": [d["key"] for d in worst],
        "coverage": round(len(checked) / 17, 2),
        "actions": actions,
        "method": "P0 -20 / P1 -9 / P2 -3 / P3 -1，按置信度折算；维度 100 分起扣，加权汇总。",
    }


def describe(score: dict[str, Any]) -> str:
    """一行给终端看。"""
    return f"健康分 {score['total']}（{score['grade']}）"
