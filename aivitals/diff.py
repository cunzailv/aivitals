"""两次报告对比：新增了什么、修好了什么、总分涨了没有。

指纹用 check_id + 文件，不用行号 —— 行号会随无关改动漂移，
拿行号对比会把「改了一行空白」算成修好又复发。
"""
from __future__ import annotations

from typing import Any

SEV_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}


def _items(report: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for f in report.get("findings") or []:
        ev = (f.get("evidence") or [{}])[0]
        out.append({
            "check_id": f.get("check_id"),
            "title": f.get("title"),
            "severity": f.get("severity"),
            "layer": f.get("layer"),
            "file": ev.get("file", ""),
            "line": ev.get("line", 0),
        })
    return out


def _key(f: dict[str, Any]) -> str:
    return f"{f['check_id']}|{f['file']}"


def compare(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    old = _items(before)
    new = _items(after)
    old_keys = {_key(f) for f in old}
    new_keys = {_key(f) for f in new}

    added = [f for f in new if _key(f) not in old_keys]
    fixed = [f for f in old if _key(f) not in new_keys]
    same = len(new_keys & old_keys)

    def sort(rows):
        return sorted(rows, key=lambda x: (SEV_ORDER.get(x["severity"], 9), x["check_id"]))

    bs = (before.get("score") or {}).get("total")
    as_ = (after.get("score") or {}).get("total")
    delta = round(as_ - bs, 1) if isinstance(bs, (int, float)) and isinstance(as_, (int, float)) else None
    return {
        "before": {"total": bs, "grade": (before.get("score") or {}).get("grade")},
        "after": {"total": as_, "grade": (after.get("score") or {}).get("grade")},
        "delta": delta,
        "added": sort(added),
        "fixed": sort(fixed),
        "unchanged": same,
        "verdict": "退步" if (delta is not None and delta < 0) else ("进步" if (delta or 0) > 0 else "持平"),
    }


def to_markdown(d: dict[str, Any]) -> str:
    b, a = d.get("before") or {}, d.get("after") or {}
    lines = ["## 本次改动对比", ""]
    if d.get("delta") is None:
        lines.append("缺少可用分数，只列条目差异。")
    else:
        sign = "+" if d["delta"] >= 0 else ""
        lines.append(f"健康分 {b.get('total')} → {a.get('total')}（{sign}{d['delta']}）· {d['verdict']}")
    lines += ["", f"新增 {len(d['added'])} 条 · 修好 {len(d['fixed'])} 条 · 仍存在 {d['unchanged']} 条", ""]
    for label, rows in (("新增（本次引入）", d["added"]), ("修好（本次消除）", d["fixed"])):
        if not rows:
            continue
        lines += [f"### {label}", "", "| 级别 | 规则 | 位置 |", "|---|---|---|"]
        for f in rows[:30]:
            loc = f"`{f['file']}:{f['line']}`" if f["line"] else f"`{f['file']}`"
            lines.append(f"| {f['severity']} | {f['check_id']} {f['title']} | {loc} |")
        if len(rows) > 30:
            lines.append(f"| … | 另有 {len(rows) - 30} 条 | |")
        lines.append("")
    return "\n".join(lines)
