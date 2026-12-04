"""回归闸门：样例召回必须 100%，干净样例不许误报，否则退出码 1。

    python3 evals/gate.py

与 `aivitals eval` 共用 aivitals/evaluation.py，口径只有一份。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aivitals import evaluation  # noqa: E402

MIN_RECALL = 1.0


def main() -> int:
    summary, errs, ok = evaluation.run_all(ROOT / "fixtures", ROOT / "aivitals" / "data" / "checks", MIN_RECALL)
    for e in errs:
        print(f"[rules] {e}", file=sys.stderr)
    print(json.dumps({k: v for k, v in summary.items() if k != "cases"}, ensure_ascii=False, indent=1))
    for row in summary["cases"]:
        flag = "ok" if not row["missed"] and not row["false_positive"] else "FAIL"
        print(f"  {row['case']:<26} {row['hit']}/{row['expect']}  fp={row['false_positive']}  {flag}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
