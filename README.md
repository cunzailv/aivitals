# AIVitals · AI 项目体征平台

给任意一个 AI 项目做**证据级体检**：架构缺哪层、哪里必然出 bug、对外宣称与代码是否对得上，最后给出一个能追踪趋势的**健康分**。每条结论都能回溯到 `file:line`。

100% 本地运行：代码不出本机，不训练、不上传、不留存。

[![ci](https://github.com/cunzailv/aivitals/actions/workflows/ci.yml/badge.svg)](https://github.com/cunzailv/aivitals/actions/workflows/ci.yml)
[![rules](https://img.shields.io/badge/rules-56%20%2F%2017%20layers-4f46e5)](aivitals/data/checks)
[![python](https://img.shields.io/badge/python-3.10%2B-3776ab)](pyproject.toml)

![工作台](docs/screenshot.png)

```
aivitals scan ./your-ai-project          # 命令行体检
aivitals serve                           # 打开本地工作台（127.0.0.1:7878）
```

## 它回答四个问题

| 问题 | 怎么答 | 证据 |
|---|---|---|
| 架构缺哪层 | 先识别项目类型与成熟度，再按 17 层核对运行时能力 | 文件 / 配置 / 依赖 |
| 哪里必然出 bug | 56 条 AI 项目特有的架构级反模式，不是通用 SAST | `file:line` |
| 宣称和实现是否一致 | 声明 → 谓词 → 代码探针 → 四态判定 | 声明原文 + 代码 |
| 先修哪个、有没有变好 | 健康分 + 五维 + 与上次的 diff | 规则 ID + 证据 |

## 为什么不是又一个「AI 点评器」

1. **规则是资产，LLM 是工具**。56 条规则是结构化 YAML，可执行、可回归、可被 PR 修改；结论必须带证据，无证据直接丢弃。
2. **先画像，再判定**。同一规则在 `prototype` / `internal` / `production` / `multi_tenant` 四档结论不同，报告必须打印按哪档判。
3. **覆盖率不足就不给健康结论**。语言没覆盖、层没跑到、规则不适用，都会写进「覆盖与局限」，不会输出一个假的 `adequate`。
4. **平台化，不是一次性脚本**。配置分层覆盖、健康分、报告 diff、本地工作台、行内精确抑制，都是可验证的能力，不是 README 里的一句话。

## 1.0 新增

- **健康分**：0–100，A–E 等级，五个维度（架构完整性 / 知识与工具 / 安全与隔离 / 可靠与可观测 / 交付与成本），扣分按严重级 × 置信度加权，输出「先修这几条」。
- **配置热生效**：`~/.aivitals/config.json` → `<项目>/.aivitals/config.json` → `--config`，可停用规则、改级别、排除路径、加自定义规则目录；UI 里改完下一次体检立即生效，重装不丢。
- **行内精确抑制**：`# aivitals: ignore L02-P1-026` 只压一处，不关整条规则，也不影响评分；`# aivitals: ignore-file` 压整个文件。
- **逐文件检测**：`scope: file` 让「一个文件写了超时」不再掩盖「另一个文件没写」；新增 `regex_near` 支持上下文判定（shell 注入这类必须看邻近代码）。
- **本地工作台**：`aivitals serve` 起一个零依赖的单页应用，五个 tab（概览 / 全部结论 / 规则 / 配置 / 历史），改规则、改 JSON 配置后自动重跑，`/api/*` 全部可脚本调用。
- **报告 diff**：指纹用 `check_id + 文件`，不因行号漂移误判；报告顶部显示「较上次 +/-、新增、修好」。
- **规则 24 → 56 条**，覆盖 17 层与 Python/TS/JS/Go/Java/Dockerfile；新增 5 个标注样例，召回 48/48、误报 0。
- **MCP 升级**：`audit_repo` 支持 `format=json`，直接给 Agent 结构化分数与 findings，并读取项目配置。

## 安装

```bash
pip install aivitals        # 尚未上传 PyPI（名称 aivitals 此前未被占用），先用下面任一方式
```

三种免账号方式：

```bash
# 1) 直接装 wheel（不需要 PyPI 账号，也不需要 git）
pip install "https://github.com/cunzailv/aivitals/raw/main/releases/aivitals-1.0.0-py3-none-any.whl"

# 2) 从仓库装
pip install "git+https://github.com/cunzailv/aivitals.git"

# 3) 源码（开发用）
git clone https://github.com/cunzailv/aivitals.git && cd aivitals && pip install -e .
```

国内直连 github.com 超时就加代理前缀：

```bash
pip install "https://gh-proxy.com/https://github.com/cunzailv/aivitals/raw/main/releases/aivitals-1.0.0-py3-none-any.whl"
```

`aivitals --version` 应输出 `aivitals 1.0.0`。唯一运行依赖是 `pyyaml`。

## 快速开始

```bash
aivitals checks                                # 列出 56 条规则与 17 层归属（含启用状态）
aivitals scan ./repo                           # 默认输出 md + json + html + sarif
aivitals scan https://github.com/org/repo --out ./aivitals-report
aivitals scan ./repo --doc README.md           # 体检 + 宣称对正，合并成一份报告
aivitals scan ./repo --diff last-report.json   # 与上次报告对比，只关心新增与修好
aivitals serve --path ./repo --open            # 打开本地工作台
aivitals config --root ./repo                  # 打印当前生效配置（含来源）
aivitals config --root ./repo --init           # 把生效配置落到 .aivitals/config.json
aivitals claims ./repo --doc README.md         # 只做声明校验
aivitals scan ./repo --baseline .aivitals.json --update-baseline   # 建立基线
aivitals eval --verbose                        # 用标注样例跑召回/误报
aivitals mcp                                   # 以 MCP Server 运行，给 AI 客户端调用
aivitals workflow run audit --path .           # 一条命令跑完体检 + 声明对正
```

`--maturity production` 覆盖档位；`--fail-on P0` 让 CI 在 P0 时失败（退出码 2）；`--format` 可只出 `json`。

## 本地工作台

```bash
aivitals serve                         # http://127.0.0.1:7878
aivitals serve --path ./repo --port 7878 --open
```

- **概览**：健康分与等级、较上次的 delta、P0/P1、层覆盖率、五维条形、「先修这几条」、最近体检（点一行直接打开那次报告）。
- **全部结论**：按 P0–P3 过滤 + 关键词搜索，每条带证据与修法。
- **规则**：56 条规则的开关与级别下拉；改完自动写配置并自动重跑，报告立即更新。
- **配置**：JSON 编辑器，保存即生效；可恢复磁盘版本。
- **历史**：健康分 SVG 折线 + 历次体检，HTML/MD 报告一键下载。

数据在 `~/.aivitals`（`AIVITALS_HOME` 可覆盖）：`projects.json` + `runs/<run_id>/{meta,report.json,report.md,report.html}`。配置写在项目的 `.aivitals/config.json`，**重装、重建、换机器拷贝仓库都还在**——这一点有端到端测试兜着。

HTTP API（工作台就是这些接口的第一个客户端）：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 存活与版本 |
| GET | `/api/state?path=` | 项目列表 + 每个项目最近一次结果 |
| POST | `/api/projects` | `{"path": "..."}` 添加项目 |
| POST | `/api/scan` | `{"path","maturity"}` 跑一次体检 |
| GET | `/api/runs?path=` | 历史运行 |
| GET | `/api/runs/<id>` | 单次完整报告 |
| GET | `/api/runs/<id>/file/report.{md,html,json,sarif}` | 报告下载 |
| GET | `/api/rules?path=` | 规则 + 启用状态（读项目配置） |
| POST | `/api/rules/<id>` | `{"path","enabled","severity"}` 写项目配置 |
| GET/PUT | `/api/config` | 读/写项目配置 |
| GET | `/api/trend?path=` | 健康分趋势点 |

## 配置

```json
{
  "maturity": "production",
  "fail_on": "P1",
  "formats": ["json", "md", "html"],
  "ignore_paths": ["fixtures/**", "tests/**"],
  "ignore_rules": ["L16-P2-055"],
  "severity": {"L02-P1-025": "P3"},
  "extra_checks": ["./rules-local"],
  "docs": ["README.md", "docs/architecture.md"]
}
```

覆盖顺序：内置默认 → `~/.aivitals/config.json` → `<项目>/.aivitals/config.json` → `--config`。未知键只告警不崩，`save()` 只写已知键。

精确到一处的抑制写在代码里（不关规则、不扣分、报告里单列）：

```python
# aivitals: ignore L02-P1-026 —— 这行是检测器自己的框架识别正则
web = bool(re.search(r"FastAPI\(|Flask\(", text_all))
```

细节见 [`docs/platform.md`](docs/platform.md)。

## 健康分怎么算

| 维度 | 覆盖层 | 权重 |
|---|---|---|
| 架构完整性 | L1 / L2 / L5 / L6 | 0.24 |
| 知识与工具 | L7 / L8 / L9 / L10 | 0.20 |
| 安全与隔离 | L3 / L14 / L15 | 0.22 |
| 可靠与可观测 | L4 / L11 / L12 / L13 | 0.20 |
| 交付与成本 | L16 / L17 | 0.14 |

单维从 100 起扣：P0 −20、P1 −9、P2 −3、P3 −1，再乘置信度系数（high 1.0 / medium 0.7 / low 0.4），最低 0；未测维度不参与加权。总分即加权平均，A ≥ 90、B ≥ 80、C ≥ 70、D ≥ 60，其余 E。

自检（本仓库，排除 `fixtures/` 与 `tests/` 这些故意写坏的样例）：**100 / A**，另有 3 处 `aivitals: ignore` 行内注记，报告里会单独列出而不是偷偷消失。

## 喂资料：让它越用越准

规则库不是写完就停。把一份架构报告或踩坑清单喂进去：

```bash
aivitals ingest --source ./报告.docx --id geo-2026
```

它会切节、抽候选、标好层与级别，产出 `_draft/geo-2026.candidates.yaml` 待审清单。**候选不参与扫描**，人工补上 `detect` 与 fixture 后才会生效——细节见 [`docs/ingest.md`](docs/ingest.md)。

## 复制给 AI：最省事的用法

不想开终端，就把下面整段粘给 Claude / Cursor / ChatGPT / 豆包，它会自己装、自己扫，并按证据汇报：

```text
用 AIVitals 给当前仓库做架构体检，结论必须来自报告，不要凭印象点评。

1) 先确认可用：aivitals --version
   没有就安装：pip install "https://github.com/cunzailv/aivitals/raw/main/releases/aivitals-1.0.0-py3-none-any.whl"
   （国内网络超时就换成 https://gh-proxy.com/https://github.com/cunzailv/aivitals/raw/main/releases/aivitals-1.0.0-py3-none-any.whl）

2) 扫描，并把 README 的宣称一起对正：
   aivitals scan . --doc README.md --format md,json --out .aivitals-report

3) 读 .aivitals-report/report.md，按这个格式回答：
   【结论】健康分与等级、总体（critical_gaps/weak/adequate/…）、P0 与 P1 数量、最该先修的一条
   【P0 清单】每条给 `文件:行号 · 问题 · 为什么在这档位会出事 · 最小改法`
   【宣称对正】contradicted / unsupported 的条目逐条列，附声明原文与代码证据
   【覆盖与局限】原样说明哪些语言/层没覆盖
   【下一步】按依赖顺序 1-3 个动作

约束：没有 file:line 证据的结论不写；先给方案，不要直接改代码；不评「架构优雅」这类主观项。
```

其它场景直接打印现成提示词，`--copy` 会同时进剪贴板（macOS）：

```bash
aivitals prompt --for audit --copy     # 体检
aivitals prompt --for claims            # 只做 README 宣称对正
aivitals prompt --for fix               # 按报告逐条修，每轮复检
aivitals prompt --for ci                # 接 CI 门禁
aivitals prompt --for platform          # 让 AI 操作工作台/API
aivitals prompt --for audit --lang en   # 英文版
```

完整模板见 [`docs/prompts.md`](docs/prompts.md)。

## 智能体 / 技能 / 工作流

除了命令行，还自带 3 个智能体、3 个技能、3 条工作流，可直接铺进 AI 客户端：

```bash
aivitals agent list      # aivitals-auditor / aivitals-claims / aivitals-fixer
aivitals skill list      # audit / claims / fix
aivitals workflow list   # audit / pr-gate / fix-loop
aivitals export --to .claude   # 一次性导出到项目（agents + skills + workflows）
```

| 资产 | 作用 |
|---|---|
| `aivitals-auditor` | 体检官：跑 scan、读报告、按证据汇报，不改代码 |
| `aivitals-claims` | 声明对正官：四态判定，`contradicted` 必须给 `file:line` |
| `aivitals-fixer` | 修复官：一次只改一条 P0，改完用 baseline 复检 |
| `workflow run audit` | 本地体检：scan + README 对正 |
| `workflow run pr-gate` | CI 门禁：建基线 → `--fail-on P0`，P0 时退出码 2 |
| `workflow run fix-loop` | 修复前后对比，只关注新增与消失 |

工作流是**真执行**的（`aivitals workflow run pr-gate --path .` 会真的跑完并返回退出码），不是文档示例。语法与导出细节见 [`docs/agents.md`](docs/agents.md)。

## 给 AI 用（MCP）

`aivitals mcp` 起一个 stdio MCP Server，四个工具：

| 工具 | 作用 |
|---|---|
| `audit_repo` | 扫描仓库，返回带证据的分级报告；`format=json` 时返回健康分 + 结构化 findings |
| `verify_claims` | 文档宣称 vs 代码实现，四态判定 |
| `list_checks` | 列出规则与层级 |
| `explain_check` | 解释单条规则：后果、改法、依据 |

`audit_repo` 会读项目 `.aivitals/config.json`，所以 Agent 调用的口径和工作台、CI 完全一致。Claude Desktop / Cursor 的配置见 [`docs/mcp.md`](docs/mcp.md)。

## 放进 CI

GitHub Action（`action.yml`）：

```yaml
- uses: cunzailv/aivitals@main
  with:
    path: .
    fail-on: P0
```

或直接：

```bash
aivitals scan . --fail-on P0 --format md,sarif --out aivitals-report
```

SARIF 可直接上传到 GitHub Code Scanning，PR 里出批注。仓库自带的 CI 还会跑：41 个单测、`evals/gate.py`（召回 48/48、误报 0）、平台端到端、自检 `--fail-on P1`、MCP 冒烟。

## 输出

- `report.md`：健康分 + 五维 + 「先修这几条」，再按层分组的完整结论
- `report.json`：`schema_version 1.0`，含 score / findings / suppressed / skipped / claims / diff
- `report.sarif`：GitHub Code Scanning / VS Code 直接读，PR 行内批注
- `report.html`：单文件仪表盘（分数环、维度条、级别筛选、打印样式），可直接发给客户

## 当前状态（v1.0.0，诚实版）

已实现：

- 项目画像（类型 / 档位 / 语言 / 依赖 / 入口 / 部署 / 测试 / CI；HTTP 直连模型的项目也能识别为 AI 项目）
- **56 条规则，覆盖全部 17 层**，含 Python / TS / JS / Go / Java / Dockerfile 专用规则
- 静态检测：regex / 逐文件 / 邻近匹配 / 文件存在性 / 依赖 / 组合条件
- 证据链：每条结论附最多 3 条 `file:line`，无证据不进报告
- 健康分 + 五维 + 等级 + 行动清单；报告 diff（新增 / 修好 / delta）
- 配置分层覆盖、行内精确抑制、自定义规则目录
- 四类输出 + 退出码 + 基线；本地工作台 + HTTP API
- MCP Server（4 个工具）、GitHub Action、41 个单测、CI
- eval：5 个标注样例（Python / Go / Java / 干净基准），召回 `48/48`、误报 `0`

未实现，且**不会假装实现**：

- 覆盖 Python / TypeScript / JavaScript / Go / Java；Rust / Ruby / PHP / Kotlin / C# 仍标注「未纳入检测」
- 无 LLM 语义复核，全部规则是静态可复现的；行内抑制靠注释，不做自动修复
- 英文文档的声明识别率低于中文
- 不做依赖漏洞扫描、不做安全审计、不做运行时观测
- 工作台是本地单机（`127.0.0.1`），没有账号、多租户与远程部署

## 规则

规则在 `aivitals/data/checks/*.yaml`，按层分文件。字段与写法见 [`docs/rules.md`](docs/rules.md)，体系与管道见 [`docs/architecture.md`](docs/architecture.md)。

每条规则都带 `derived_from: L{层}/{字段}/{序号}`，指向 17 层体系里的原始条目，避免「规则凭空长出来」。

## 开发

```bash
pip install -e . pytest
python -m unittest discover -s tests   # 41 个单测
python3 evals/gate.py                  # 规则回归闸门（recall=1.0 且误报=0）
aivitals scan . --fail-on P1           # 自检
aivitals serve --path .                # 起工作台看效果
```

## 边界

- 不做安全审计，不替代渗透测试，不出 CVE 结论
- 不评模型能力、不评技术选型偏好、不评「架构优雅」
- claim 结论只写「未找到证据」或「与实现矛盾」，不做法律定性

## 许可

引擎 Apache-2.0；规则库与 17 层体系 CC-BY-4.0（见 [`LICENSE-CORPUS`](LICENSE-CORPUS)）。
