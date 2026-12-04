"""样例集回归：一处口径，CLI、eval 闸门、CI 共用。

`aivitals eval` 打印表格，`evals/gate.py` 只判断退出码，
两者都调用 `run_all`，避免出现「CLI 通过、闸门却用另一套算法」的分叉。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import detect, engine, profile as prof, rules


def run_all(fixtures: Path, checks_dir: Path, min_recall: float = 1.0) -> tuple[dict[str, Any], list[str], bool]:
    fixtures = Path(fixtures)
    checks_dir = Path(checks_dir)
    checks, errs = rules.load(checks_dir)
    names = engine.layer_names(checks_dir.parent / "architecture.json")
    cases = sorted(p for p in fixtures.iterdir() if (p / "expected.json").exists())

    rows: list[dict[str, Any]] = []
    total_expect = total_hit = total_forbid = total_fp = 0
    for case in cases:
        exp = json.loads((case / "expected.json").read_text(encoding="utf-8"))
        profile_obj, files = prof.build(case, rules.languages_covered(checks))
        result = detect.run_checks(profile_obj, files, checks, names)
        got = {f.check_id for f in result.findings}
        expect, forbid = set(exp.get("expect", [])), set(exp.get("forbid", []))
        hit, fp = len(expect & got), len(forbid & got)
        total_expect += len(expect)
        total_hit += hit
        total_forbid += len(forbid)
        total_fp += fp
        rows.append({
            "case": case.name,
            "expect": len(expect),
            "hit": hit,
            "recall": round(hit / len(expect), 4) if expect else 1.0,
            "false_positive": fp,
            "maturity_expected": exp.get("maturity"),
            "maturity_actual": profile_obj.maturity,
            "missed": sorted(expect - got),
            "extra": sorted(got - expect),
            "score": None,
        })

    recall = total_hit / total_expect if total_expect else 1.0
    summary = {
        "cases": rows,
        "expect_total": total_expect,
        "hit_total": total_hit,
        "recall": round(recall, 4),
        "false_positive": total_fp,
        "forbid_total": total_forbid,
        "min_recall": min_recall,
    }
    return summary, errs, (recall >= min_recall and total_fp == 0)
