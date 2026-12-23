<p align="center">
  <img src="assets/brand/banner.svg" alt="Architect Agent Framework" width="100%">
</p>

# Architect Agent Framework v1.0.0

**基于真实源码与需求规格的软件架构文档工程框架——规划、审批、并行编写与离线验签全流程可追溯。**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) [![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue.svg)](pyproject.toml) [![Maintained by Kyanor Team](https://img.shields.io/badge/maintained%20by-Kyanor%20Team-0f172a.svg)](NOTICE)

[English](README.md) · [Tiếng Việt](README.vi.md) · [产品官网](https://ldqanh1408.github.io/architect-agent-framework-landing/) · [快速上手](docs/operator/FIRST_RUN.md) · [安装指南](docs/operator/INSTALL.md) · [决策模型配置](docs/operator/RAIL_CONFIGURATION.md) · [参与贡献](CONTRIBUTING.md) · [支持与反馈](SUPPORT.md) · [常见问题](docs/operator/FAQ.md)

Architect Agent Framework（AAF）将真实的代码仓库、数据/接口 Schema、架构图与需求规格说明书（SRS）转化为结构化、可离线校验的 Markdown 架构工作区（`architecture/`）。与一次性生成的自由文本不同，AAF 通过你现有的 AI 编程宿主（Harness）协调源码采集、证据驱动的架构树规划、结构化人工审批、宿主托管并行编写以及离线密码学验签。

### 核心优势

- **严格以真实源码为依据**：解析代码、Schema、图表、配置与 Markdown 需求文档，精确锚定文件路径与行号，采用 Fail-Closed（失败即阻断）门禁，杜绝凭空编造。
- **先审后写，变更可控**：完整预览 6 大架构分层（`00-plan/`、`00-system-views/`、`01-global-strategy/`、`02-domains/`、`03-cross-cutting/`、`04-delivery/`），必须通过绑定规划摘要的结构化 `approve` 确认后才开始生成文档。
- **零静态契约冗余**：运行时直接从 `exported_skills/` 中的技能包动态推导文档树（document tree）、页面类型（page classes）和证据词表（evidence vocabulary）。
- **离线验签与漂移追踪**：提供 `architect-runtime verify` 离线校验 Ed25519 完成凭证与证据锚点；源码或需求变更时，用 `/architect-change` 仅重开受影响页面。

### 端到端流水线（Stage 0 → Stage 4）

```mermaid
flowchart LR
    S0["Stage 0<br/>探测与澄清"]
    S1["Stage 1<br/>采集与审计"]
    S2["Stage 2<br/>规划与审批"]
    S3["Stage 3<br/>并行编写"]
    S4["Stage 4<br/>验证与签发凭证"]
    C["/architect-change<br/>漂移增量重开"]

    S0 -->|"DP-01 领域技能<br/>上下文 · 语言"| S1
    S1 -->|"C1..C6 覆盖率<br/>独立取证审计"| S2
    S2 -->|"DP-TASK · 6 层树<br/>approve_tree 门禁"| S3
    S3 -->|"宿主并行波次<br/>单次任务租约"| S4
    S4 -.->|"源码/需求变更"| C
    C -.->|"仅重开受影响页"| S3
```

| 阶段 | 核心动作 | Fail-Closed 门禁 | 产出工件 |
|---|---|---|---|
| **Stage 0 · 探测与澄清** | 扫描源码提取结构化事实；跨集群排序激活领域技能（`DP-01`） | 人工确认限界上下文与文档语言（`/architect-clarify`） | `.aaf/project-passport.json`, `source-facts.json` |
| **Stage 1 · 采集与审计** | 解析代码、Schema、图表与 SRS 写入权威账本，核算 C1–C6 覆盖率 | `harvest-auditor-agent` 逐字核验磁盘源码引文 | `canonical-architecture-ledger.json`, `coverage-ledger.json` |
| **Stage 2 · 规划与审批** | 求解 6 层文档树，激活兼容任务技能（`DP-TASK`），分配条款与表单 | 绑定规划摘要的结构化 `approve_tree` 审批（`/architect-approve`） | `tree-preview.json`, `plan-allocation.json` |
| **Stage 3 · 并行编写** | 宿主按依赖波次并行调度专业子代理，每次写入携带单次租约 | PathGuard 写范围隔离，拒绝任何无租约写入 | `architecture/00-plan/` → `04-delivery/` Markdown 文档 |
| **Stage 4 · 验证与签发凭证** | 独立批判审查、DAG 无环校验与引文蕴含核验（`DP-CITE`） | Ed25519 离线可验签名覆盖全量文档与证据锚点 | `architecture/RUN-REPORT.md`, 签名完成凭证 |

**交付成果**：`architecture/` 下可审查的架构文档、`architecture/RUN-REPORT.md` 审计报告，以及可离线校验的签名凭证（`architect-runtime verify`）。AAF 以 Python CLI（`architect-runtime` / `architect-cli`）、11 工具 stdio MCP 服务器及宿主 Hook 形式运行——无需注册账号、零遥测上报。

**发布状态**：`1.0.0` 预发布阶段。全部 12 个宿主描述符均处于 `supported_unverified`（调用形状已通过契约测试；待补齐真实宿主 T3 存档记录，`host_verified: false`）。**Claude Code（`claude`）** 与 **DeepSeek Harness（`dsh`）** 为主要集成宿主。详见 [支持矩阵](docs/operator/SUPPORT_MATRIX.md)、[宿主限制](docs/operator/HOST_LIMITS.md) 与 [用户指南](docs/USER_GUIDE.md)。

---

## 1. 快速开始

需要 Python 3.12 或更高版本及一个 AI 编程宿主。在源码目录创建并激活虚拟环境，安装运行时。

```bash
git clone https://github.com/ldqanh1408/architect-agent-framework.git
cd architect-agent-framework
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock.txt
python -m pip install --no-deps -e .
```

PowerShell 中使用 `.\.venv\Scripts\Activate.ps1` 激活。

Claude Code 可在已激活的环境中打开项目并运行 `claude --plugin-dir /absolute/path/to/architect-agent-framework`（在 Windows 上请确认 `python3` 指向虚拟环境而非 Microsoft Store 别名）。DeepSeek Harness 可先预览再安装机器级注册。

```bash
architect-runtime install --harness dsh --dry-run
architect-runtime install --harness dsh
```

安装后重启 DSH。请保留 checkout 和虚拟环境的安装路径。若分析的是源码仓库（而非纯 SRS 文档工作区），请同时安装 [CodeGraph v1.6.5](docs/operator/INSTALL.md#source-code-harvesting) 并设置 `AAF_CODEGRAPH_BIN`。其他宿主需要配置 MCP 或插件，详见[宿主接入](docs/operator/HARNESS_ONBOARDING.md)和[安装指南](docs/operator/INSTALL.md)。

在已配置的宿主中打开项目，运行 `/architect-onboard`，然后运行 `/architect-design "生成系统架构文档"`。根据结构化提示澄清并审批计划。完成后使用 `/architect-verify`（或 `/architect-verify --code <dir>` 审计代码漂移），源码变更后使用 `/architect-change`。

---

## 2. HealthGrid 示例

[![HealthGrid 文档树演示视频预览](examples/healthgrid_portfolio/healthgrid-video-preview.jpg)](examples/healthgrid_portfolio/healthgrid_aaf_launch_16x9.mp4)

**[观看 HealthGrid 演示视频](examples/healthgrid_portfolio/healthgrid_aaf_launch_16x9.mp4)**（5 分 33 秒，1920×1080，16:9，约 27.7 MB）

查看 [HealthGrid 项目](examples/healthgrid_portfolio/README.md)、[需求规格](examples/healthgrid_portfolio/HealthGrid_SRS.md)、[规划树](examples/healthgrid_portfolio/STAGE2-TREE-PREVIEW.md) 与 [JSON 规划快照](examples/healthgrid_portfolio/stage2-tree-plan.json)。示例停在 Stage 2 审批后，规划了 **3,036 页**、**19,249 个章节**、**759 个批次**、**54 个领域技能**、**165 个任务技能**、**8 个限界上下文**和 **113 个跳过候选**（**0 页 Stage 3 已编写**）。

---

## 3. 决策轨道

AAF 提供两条决策轨道：**Rail B**（宿主审查代理或用户的结构化选择——无需 API Key，AAF 零外发请求）与 **Rail A**（可选自动决策模型：`jev` 或 `openai-compatible`）。默认 `auto` 模式在没有决策密钥时使用 Rail B。可运行 `architect-runtime config set decision-rail b` 显式选择 Rail B。详见[配置指南](docs/operator/RAIL_CONFIGURATION.md)。

---

## 4. 斜杠命令、专用子代理与宿主支持

### 7 个斜杠命令（`commands/`）

| 命令 | 作用 |
|---|---|
| `/architect` | 查看工作区状态、列出技能包/用户技能根目录或路由请求（只读） |
| `/architect-onboard` | 检查当前项目目录、扫描源文件并可选更新 `.gitignore` |
| `/architect-clarify` | 通过结构化问答澄清模糊需求，沉淀 `requirements/clarified-requirements.md` |
| `/architect-design` | 运行完整端到端架构设计流水线（`--profile seed\|minimal\|standard\|maximal\|portfolio`） |
| `/architect-approve` | 在新会话中恢复待审批的 Stage 2 架构树并提交结构化选择 |
| `/architect-verify` | 离线校验确定性门禁与 Ed25519 完成凭证，或通过 `--code <dir>` 进行存量代码漂移审计 |
| `/architect-change` | 检测源码/需求变更、评估影响面，仅重开受影响页面并签发新凭证 |

### 7 个专用插件代理（`agents/`）

`architect-leader`（编排主控，绝不直接改写页面）、`requirement-clarifier-agent`（Stage 0）、`harvester-analyst-agent` 与 `harvest-auditor-agent`（Stage 1 采集与独立核验）、`system-architect-agent`（Stage 2–3 规划与编写）、`spec-critic-agent` 与 `consistency-auditor-agent`（Stage 4 独立批判、Rail B 评审与跨页一致性审计）。

### 12 个宿主描述符（`contracts/harnesses/`）

10 个并行宿主默认由宿主自行管理并发度（`max_parallel: null`，仅在显式设置 `AAF_MAX_PARALLEL` 时限流），顺序宿主（`generic`、`opencode`）固定为 `max_parallel: 1`。

| 宿主 | ID | 状态 | 调度方式 | 接入说明 |
|---|---|---|---|---|
| **DeepSeek Harness** | `dsh` | `supported_unverified` | `workflow` 批量并行（宿主托管） | `architect-runtime install --harness dsh` |
| **Claude Code** | `claude` | `supported_unverified` | `Task` 并行（宿主托管） | `install.py --agent claude` 或 `claude --plugin-dir` |
| **Google Antigravity** | `antigravity` | `supported_unverified` | `invoke_subagent` 并行（宿主托管） | [通过 `agy` 注册 MCP](docs/operator/HARNESS_ONBOARDING.md#google-antigravity) |
| **OpenAI Codex** | `codex` | `supported_unverified` | `spawn_agent` 并行（宿主托管） | [Codex 插件与 MCP 配置](docs/operator/HARNESS_ONBOARDING.md) |
| **Cursor** | `cursor` | `supported_unverified` | `Task` 并行（宿主托管） | [手动 MCP 配置](docs/operator/HARNESS_ONBOARDING.md) |
| **Oh My Pi CLI** | `omp` | `supported_unverified` | `task` 并行（宿主托管） | [手动 MCP 配置](docs/operator/HARNESS_ONBOARDING.md) |
| **Nous Research Hermes** | `hermes` | `supported_unverified` | `delegate_task` 并行（宿主托管） | [手动 MCP 配置](docs/operator/HARNESS_ONBOARDING.md) |
| **Kilo Code CLI** | `kilocode` | `supported_unverified` | `new_task` 并行（宿主托管） | [手动 MCP 配置](docs/operator/HARNESS_ONBOARDING.md) |
| **OpenClaw** | `openclaw` | `supported_unverified` | `sessions_spawn` 并行（宿主托管） | [手动 MCP 配置](docs/operator/HARNESS_ONBOARDING.md) |
| **Pi Coding Agent** | `pi` | `supported_unverified` | `subagent` 并行（宿主托管） | [手动 MCP 配置](docs/operator/HARNESS_ONBOARDING.md) |
| **OpenCode** | `opencode` | `supported_unverified` | 顺序执行（`max_parallel: 1`） | `architect-runtime mcp --harness opencode` |
| **Generic MCP** | `generic` | `supported_unverified` | 顺序执行（`max_parallel: 1`） | `architect-runtime mcp --harness generic` |

### MCP 配置示例

```json
{
  "mcpServers": {
    "architect-runtime": {
      "command": "architect-runtime",
      "args": ["mcp", "--harness", "<id>"]
    }
  }
}
```

---

## 5. 隐私保护、CodeGraph 与语言覆盖

- **数据外发边界**：在 Rail A 下，AAF 仅向你配置的决策端点发送脱敏后的封闭决策请求（问题、选项 ID/标签及引用证据）；在 Rail B 下，AAF 不产生任何对外请求。编写与评审文本仅流向你所选用的编程宿主。详见 [PRIVACY.md](PRIVACY.md) 与 [SECURITY.md](SECURITY.md)。
- **CodeGraph v1.6.5（源码采集依赖）**：Stage 1 使用 [CodeGraph](https://github.com/colbymchenry/codegraph) **v1.6.5**（MIT）解析 14 种主流编程语言及 Vue/Svelte/Astro `<script>` 块的符号与导入关系（纯 SRS/文档工作区无需安装）。AAF 绝不自动下载二进制，请通过 `AAF_CODEGRAPH_BIN` 或 `PATH` 指定。
- **完整语言与框架支持矩阵**：由源码自动生成并持续防漂移校验，详见英文主文档中的 [Language & Framework Reading Coverage in 1.0.0](README.md#language--framework-reading-coverage-in-100)。

---

## 6. 本地质量门禁与测试验证

```bash
# 静态检查、ruff、mypy、生成器同步、契约预检、导入边界与 DSH Node 插件测试
python scripts/dev_check.py

# 完整可复现构建校验 + 离线 T1 / T2 测试套件
python scripts/dev_check.py --full

# 对已完成的工作区执行离线凭证与门禁验签
architect-runtime verify .
```

---

## 7. 卸载

- **Claude Code：** `/plugin uninstall architect-agent-framework`
- **DeepSeek Harness (`dsh`)：** `architect-runtime install --harness dsh --uninstall`
- **独立安装 `~/.architect` / wheel：** 删除 `~/.architect` 并执行 `pip uninstall architect-agent-framework`（卸载不会删除项目的 `architecture/` 文档）。

---

## 许可证与维护者

开源协议：[MIT License](LICENSE) — 归属声明见 [NOTICE](NOTICE)。

由 **Kyanor Team** 维护。
