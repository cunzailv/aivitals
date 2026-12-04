# 平台：配置、评分、工作台

这一页只讲 v1.0 新增的平台能力。规则体系见 [`rules.md`](rules.md)，管道见 [`architecture.md`](architecture.md)。

## 一条管道

所有入口（CLI `scan`、工作台 `/api/scan`、MCP `audit_repo`、工作流）都走 `aivitals/engine.py` 的 `scan()`：

```
画像 profile.build → 规则 detect.run_checks → 基线/行内抑制 → 评分 score.compute → 输出 report.*
```

没有再实现第二套扫描逻辑。`aivitals/evaluation.py` 同理：`aivitals eval` 与 `evals/gate.py` 共用 `run_all()`。

## 配置

三层覆盖，后者压前者，列表类字段（`ignore_rules` / `ignore_paths` / `extra_checks` / `docs`）是合并去重：

1. 内置默认（`aivitals/config.py::DEFAULTS`）
2. `~/.aivitals/config.json`（个人偏好）
3. `<项目>/.aivitals/config.json`（跟仓库走）
4. `--config <file>`（临时实验）

| 键 | 作用 |
|---|---|
| `maturity` | 覆盖档位判定（`prototype|internal|production|multi_tenant`） |
| `fail_on` | CI 失败阈值，`P0`–`P3` |
| `formats` | 默认输出集合，可只留 `["json"]` |
| `ignore_paths` | 排除目录，`fnmatch` 语义，如 `fixtures/**` |
| `ignore_rules` | 停用规则（报告里记为「配置中已停用」） |
| `severity` | 改单条规则级别，如 `{"L02-P1-025": "P3"}` |
| `extra_checks` | 追加自定义规则目录（与内置规则同格式） |
| `docs` | 默认参与宣称对正的文档 |
| `suppress` | 预留：批量抑制（当前用行内注记代替） |

未知键只记 warning，不阻断；`config.save()` 只写已知键，避免把拼错的键固化。

工作台每次请求重新读配置，所以 UI 里改完，下一次 `/api/scan` 立即生效，**不需要重启服务**。配置在项目里，重装 wheel、删 `~/.aivitals`、换机器重新 clone 都不会丢。

## 行内抑制

```python
# aivitals: ignore L02-P1-026 —— 为什么这一处可以放过
# aivitals: ignore L09-P1-042, L11-P2-046
```

- 位置：证据行本身，或上两行；文件前 8 行内写 `# aivitals: ignore-file [ids]` 压整个文件。
- 不带规则号 = 压掉该处所有规则，慎用。
- 被抑制的结论进入 `report.json` 的 `suppressed`，带 `inline_ignore: true` 与 `ignore_reason`；Markdown 报告单独一行说明数量；**不计入扣分，也不计入 P0/P1 计数**。
- 与基线抑制的区别：基线是「承认这笔历史债，但仍计分」；行内注记是「这是设计意图，不是债」。

## 评分

五维固定权重，见 `aivitals/score.py::DIMENSIONS`。单维：`max(0, 100 - Σ(基础扣分 × 置信度系数))`；总分是「已测维度」的加权平均，未测维度不进分母。

| 级别 | 扣分 | 置信度 | 系数 |
|---|---|---|---|
| P0 | 20 | high | 1.0 |
| P1 | 9 | medium | 0.7 |
| P2 | 3 | low | 0.4 |
| P3 | 1 | | |

等级：A ≥ 90、B ≥ 80、C ≥ 70、D ≥ 60、E < 60。

`actions` 最多 7 条，按「严重级 → 扣分」排序，只从已测维度里选，附证据与修法——这就是报告顶部「先修这几条」的来源。

## 报告 diff

指纹 = `check_id + 文件`，刻意不含行号：改几行代码不该让一个问题「修好了又复发」。

```bash
aivitals scan . --diff .aivitals-report/report.json --out .aivitals-report-next
```

输出 `added` / `fixed` / `unchanged` / `delta` / `verdict`（进步 / 退步 / 持平）。工作台每次体检自动与上一次比，概览顶部显示 `+3 · 新增 1 · 修好 4`。

## 工作台与 API

```bash
aivitals serve --path . --port 7878 --open
```

- `aivitals/data/ui/app.html` 是唯一 UI 源，随 wheel 一起打包（`package-data`），装完就能用。
- 服务是标准库 `ThreadingHTTPServer`，零额外依赖；默认只绑 `127.0.0.1`。
- 数据目录 `~/.aivitals`，`AIVITALS_HOME` 可改；`runs/<run_id>/` 里保留四类报告。
- API 表见 README；所有写接口都会落盘到项目配置或运行目录，刷新/重启后仍在。

## 测试

`tests/test_platform.py` 覆盖平台层：

- 配置三层优先级、列表合并、未知键 warning、severity 覆盖
- 评分好坏对比、确定性、维度可解释
- diff 的 added/fixed/delta/verdict
- `scope: file` 不掩盖违规文件、secret 与 shell 邻近匹配、AI 语义识别
- 工作台端到端：UI HTML、添加项目、体检、56 条规则、停用规则后重跑消失、改级别后生效、**重启服务后配置仍在**、报告下载、趋势三点

再往上还有 `tests/test_*.py` 的规则/检测/claims/ingest/prompts/assets 测试，合计 41 个；`evals/gate.py` 负责召回与误报门禁。
