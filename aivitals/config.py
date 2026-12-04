"""配置：全局 → 项目 → 命令行，三层覆盖，后写覆盖先写。

配置文件是一个 JSON，放在 `<项目>/.aivitals/config.json`，属于项目自己，
不随 wheel 升级丢失，也不进构建产物。服务端每次请求重新读，改完即生效。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

DEFAULT: dict[str, Any] = {
    "maturity": None,            # None = 自动判定
    "fail_on": None,             # None = 不因级别失败
    "formats": ["md", "json", "html"],
    "ignore_paths": [],
    "ignore_rules": [],
    "severity": {},              # {"L12-P1-010": "P2"}
    "extra_checks": [],          # 额外规则目录（相对仓库）
    "docs": ["README.md"],
}

KNOWN = set(DEFAULT)


@dataclass
class Config:
    data: dict[str, Any] = field(default_factory=lambda: json.loads(json.dumps(DEFAULT)))
    sources: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def __getitem__(self, key: str) -> Any:
        return self.data.get(key, DEFAULT.get(key))

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default if default is not None else DEFAULT.get(key))

    def to_dict(self) -> dict[str, Any]:
        return {"config": self.data, "sources": self.sources, "warnings": self.warnings}

    @property
    def maturity(self) -> str | None:
        v = self.data.get("maturity")
        return v if v in {"prototype", "internal", "production", "multi_tenant"} else None

    def ignored_rule(self, check_id: str) -> bool:
        return check_id in set(self.data.get("ignore_rules") or [])

    def severity_for(self, check_id: str, fallback: str) -> str:
        sev = (self.data.get("severity") or {}).get(check_id)
        return sev if sev in {"P0", "P1", "P2", "P3"} else fallback

    def ignores_path(self, rel: str) -> bool:
        import fnmatch
        return any(fnmatch.fnmatch(rel, pat) for pat in (self.data.get("ignore_paths") or []))


def _merge(base: dict[str, Any], over: dict[str, Any], source: str, warnings: list[str]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        if k not in KNOWN:
            warnings.append(f"{source}: 未知配置项 {k}（已忽略）")
            continue
        if k in {"ignore_rules", "ignore_paths", "extra_checks"}:
            out[k] = sorted(set(list(out.get(k) or []) + list(v or [])))
        elif k == "severity":
            out[k] = {**(out.get(k) or {}), **(v or {})}
        elif k == "formats":
            out[k] = [str(x).lower() for x in (v or [])]
        else:
            out[k] = v
    return out


def load(root: Path | None = None, explicit: Path | None = None, home: Path | None = None) -> Config:
    """读配置。顺序：默认 → 全局 → 项目 → 显式指定。"""
    cfg = Config()
    candidates: list[Path] = []
    if home is not None:
        candidates.append(Path(home) / "config.json")
    else:
        candidates.append(Path("~/.aivitals/config.json").expanduser())
    if root is not None:
        candidates.append(Path(root) / ".aivitals" / "config.json")
    if explicit is not None:
        candidates.append(Path(explicit).expanduser())

    for path in candidates:
        if not path.exists():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            cfg.warnings.append(f"{path}: 读取失败 {e}")
            continue
        if not isinstance(raw, dict):
            cfg.warnings.append(f"{path}: 顶层必须是对象")
            continue
        cfg.data = _merge(cfg.data, raw, str(path), cfg.warnings)
        cfg.sources.append(str(path))
    return cfg


def save(path: Path, data: dict[str, Any]) -> Path:
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = {k: v for k, v in data.items() if k in KNOWN}
    path.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def project_path(root: Path) -> Path:
    return Path(root) / ".aivitals" / "config.json"


def home_dir() -> Path:
    import os
    return Path(os.environ.get("AIVITALS_HOME", "~/.aivitals")).expanduser()


def read_config_file(path: Path) -> dict[str, Any]:
    if not Path(path).exists():
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}
