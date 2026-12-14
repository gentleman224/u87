# 3BP MCP Server 集成与交接文档 (`MCP_HANDOFF.md`)

> 面向 Codex 与 Antigravity 的跨项目、本地零依赖 **3BP MCP Server** 架构说明、安装指南、协议契约与联调验收清单。
> 分支：`feat/mcp-skill-integration`（基线：`origin/dev/custom-routing` @ `4faa032`）

---

## 1. 定位与架构复用地图 (Architecture & Reuse Map)

本轮聚焦 **本地、低资源、跨项目可复用** 的 3BP MCP stdio 服务（不引入任何 Skill 文件或 `/3bp` 斜杠命令），由 **Codex** 与 **Antigravity** 共同接入同一份本地 3BP 状态库（`$TRIBODY_HOME` 或仓库 `data/`）。两个客户端的模型通过 MCP `initialize.instructions` 与自描述 Tool Schema，从自然语言直接发现并调用 3BP 能力，支持 **双向协同**（无论是 Gemini 还是 Codex 收到用户请求，均可作为当前协调者发起路由、派发、互审与控制）。

### 模块复用映射（零重复造轮子）

| 新增/修改文件 | 职责 | 复用的现有 `dev/custom-routing` 模块 |
|---|---|---|
| `tribody/mcp_server.py` | 零依赖 JSON-RPC 2.0 stdio MCP 服务端、12 个工具、4 个只读资源、多层防递归/防重/确认闸门 | `scheduler.Scheduler`、`strategy.{effective, save_strategy, validate, digest, availability, route, DEFAULTS}`、`routing.{evaluate_routing, evaluate_gate_budget, reserve_advisor_gate}`、`store.TriBodyStore`、`verify.{snapshot_hash, create_receipt, verify_receipt}`、`worker.command`、`antigravity.AntigravityMonitor`、`probe.probe_environment` |
| `tribody/mcp_install.py` | Codex (`config.toml`) & Antigravity (`mcp_config.json`) 一键生成、幂等合并安装器与 `--doctor` 诊断 | `config.{_atomic_write_json, _replace_with_retry, repo_root, resolve_data_dir}` + Python 标准库 `tomllib` |
| `tribody/__main__.py` | 新增 `mcp` 与 `mcp-install` 子命令（完全向后兼容所有既有 CLI） | 无破坏性改动 |
| `tests/test_mcp_server.py` | 协议生命周期、stdio 纯净度、子进程端到端、7 组工具、硬安全护栏、安装器幂等合并单测 | 全程使用临时目录与 Mock Worker，**零真实模型调用** |
| `web/orbit.js`, `web/styles.css`, `scripts/verify_browser.py` | 仅手术式移除首页星盘底部 Gemini/Codex/Claude 彩色小球图例，完整保留 `#quotaGrid` 高亮联动与 `/orbit` 独立页 | 其余视觉设计完全冻结 |

### 跨项目复用设计要点

- **不绑定 `cwd` 到 3BP 仓库**：安装器在客户端配置中写入 `env.PYTHONPATH=<3bp_repo_root>` 与 `env.TRIBODY_HOME=<3bp_data_dir>`，而将工作目录留给 Codex / Antigravity 当前打开的任意目标项目。
- **单数据目录共享状态**：多个项目共享同一套额度、策略与任务台账，同时每个任务强制绑定规范化目录摘要 `workspace_id = sha256(normcase(workspace))`，保证工作区隔离。
- **角色自动感知**：Codex 配置默认注入 `TRIBODY_MCP_CALLER_ROLE=executor`，Antigravity 配置默认注入 `TRIBODY_MCP_CALLER_ROLE=hub`；每次调用也可显式传 `coordinator_role` 覆盖。

---

## 2. 安装与配置指南 (Codex & Antigravity Setup)

### 2.1 一键预览 / 安装 / 体检

在 3BP 仓库根目录执行（默认 dry-run，不修改任何本机文件）：

```bash
# 1. 预览 Codex 与 Antigravity 的配置片段及 CLI 命令（零写入）
python3 -m tribody mcp-install --client all --dry-run

# 2. 幂等写入两端全局配置（保留所有既有配置、注释与其他 MCP 服务）
python3 -m tribody mcp-install --client all --apply

# 3. 体检当前安装状态
python3 -m tribody mcp-install --doctor
```

支持的常用参数：
- `--client codex|antigravity|all`
- `--apply` / `--dry-run` / `--doctor` / `--json`
- `--data-dir <path>`（指定共享 `TRIBODY_HOME`）
- `--codex-config <path>`（默认 `$CODEX_HOME/config.toml` 或 `~/.codex/config.toml`）
- `--agy-config <path>`（默认官方全局路径 `~/.gemini/config/mcp_config.json`；如检测到旧版 `~/.gemini/antigravity/mcp_config.json` 会在输出中提示，可按需用 `--agy-config` 指定，或指向项目级 `.agents/mcp_config.json`）

### 2.2 OpenAI Codex 手动配置（官方规范）

**方式 A：CLI 一键添加**

```bash
codex mcp add tribody \
  --env PYTHONUTF8=1 \
  --env PYTHONPATH=<repo_root> \
  --env TRIBODY_HOME=<data_dir> \
  --env TRIBODY_MCP_CALLER_ROLE=executor \
  -- python3 -m tribody mcp
```

**方式 B：写入 `~/.codex/config.toml`（CLI / IDE 扩展 / ChatGPT Desktop 共享）**

```toml
[mcp_servers.tribody]
command = "python3"
args = ["-m", "tribody", "mcp"]
enabled = true
startup_timeout_sec = 15
tool_timeout_sec = 660

[mcp_servers.tribody.env]
PYTHONUTF8 = "1"
PYTHONPATH = "<repo_root>"
TRIBODY_HOME = "<data_dir>"
TRIBODY_MCP_CALLER_ROLE = "executor"
```

在 Codex 中执行 `codex mcp list` 或在 TUI 中输入 `/mcp` 确认 `tribody` 已连接。

### 2.3 Google Antigravity 手动配置（官方规范）

**方式 A：`agy` CLI 一键添加**

```bash
agy mcp add \
  -e PYTHONUTF8=1 \
  -e PYTHONPATH=<repo_root> \
  -e TRIBODY_HOME=<data_dir> \
  -e TRIBODY_MCP_CALLER_ROLE=hub \
  tribody -- python3 -m tribody mcp
```

**方式 B：写入 `~/.gemini/config/mcp_config.json`（Antigravity App / IDE / `agy` CLI 共享）**

```json
{
  "mcpServers": {
    "tribody": {
      "command": "python3",
      "args": ["-m", "tribody", "mcp"],
      "env": {
        "PYTHONUTF8": "1",
        "PYTHONPATH": "<repo_root>",
        "TRIBODY_HOME": "<data_dir>",
        "TRIBODY_MCP_CALLER_ROLE": "hub"
      },
      "timeoutSeconds": 120
    }
  }
}
```

> 说明：Windows 环境可将 `command` 设为对应虚拟环境或本机 `python.exe` 绝对路径（`mcp-install` 自动使用当前 `sys.executable`）。在 Antigravity 中可通过 `agy mcp list` 或 `/mcp` 验证连接。

---

## 3. MCP 协议契约与接口清单 (Tools & Resources Contract)

### 3.1 传输与生命周期

- **传输层**：标准 MCP stdio（UTF-8，单行换行分隔 JSON-RPC 2.0，不含内嵌换行）。
- **stdout 纯净度**：服务在工具执行期间通过 `contextlib.redirect_stdout(stderr)` 强制隔离标准输出，确保 stdout 永远只包含合法 JSON-RPC 帧；所有诊断信息仅写 stderr。
- **协商版本**：支持 `2025-11-25`、`2025-06-18`（默认）、`2025-03-26`、`2024-11-05`。当协商版本 >= `2025-06-18` 时，工具响应同时返回 `content[0].text` 与 `structuredContent`。
- **`initialize.instructions`**：前 512 字符完全自包含（遵循 Codex 官方 MCP 最佳实践），概括三体角色分工、自然语言触发时机、双向协同、Claude 关口约束及派发先预演后确认规则。

### 3.2 暴露工具（12 个，覆盖 7 大能力域）

| 能力域 | 工具名 | 只读 | 核心输入 | 行为与复用说明 |
|---|---|---|---|---|
| 1. 额度与忙闲 | `tribody_get_status` | 是 | `project?`, `priority?`, `include_probe?` | 返回三体额度、忙闲状态、`ready/low/blocked/unknown` 可用性、动态路由摘要、顾问 5h 关口余额、活动会话及护栏状态；严格保持 **Codex 额度独立隔离**（不从 Antigravity `claude_gpt` 池推断） |
| 2. 自然语言建单/拆解 | `tribody_create_task` | 否 | `goal`, `intent?`, `non_goals?`, `acceptance_criteria?`, `domain?`, `workspace?`, `idempotency_key?`, `auto_decompose?`, `subtasks?` | 自动推断领域（或显式指定），创建单轴任务或拆解为结构化子任务，绑定 `workspace_id` 并支持 `idempotency_key` 去重 |
| 3. 策略查询 | `tribody_get_strategy` | 是 | `project?` | 返回当前生效版本化策略、`revision` 摘要、执行器档位（`sol`/`astra63`）与 5 套内置预设 |
| 3. 策略切换/定制 | `tribody_update_strategy` | 否 | `project?`, `preset?`, `division_matrix?`, `mutual_review?`, `thresholds?`, `executor_profile?`, `revision?` | 切换预设（`gemini_codex_default` / `balanced_three_body` / `engineering_sprint` / `creative_aesthetic_lead` / `quota_conservation`）或局部覆盖；经 `strategy.validate` 与 `save_strategy` 校验并支持乐观并发 `revision` |
| 4. 智能路由 | `tribody_route_task` | 是 | `title`, `domain?`, `project?`, `size?`, `priority?`, `coordinator_role?`, `workspace?` | 结合实时额度、忙闲与策略计算主责/复核者/轨道/`route_id`，输出双向协同方向（`handoff_direction`、`should_delegate`） |
| 4. 双向派发 | `tribody_dispatch_task` | 否 | `title`, `domain?`, `project?`, `size?`, `priority?`, `workspace?`, `coordinator_role?`, `confirm?`, `route_id?`, `idempotency_key?`, `execute_worker?`, `cli_model?` | 默认 `confirm=false` 仅预演（零副作用）；`confirm=true` 校验 `route_id`、`idempotency_key`、防递归、防重复派发与工作区隔离；`execute_worker=true` 时经 `scheduler.claim/finish` 闭环并向子进程注入防递归环境变量 |
| 5. 跨模型互审 | `tribody_request_review` | 否 | `task_id`, `author_role`, `reviewer_role`, `brief`, `receipt_hash?`, `workspace?`, `compute_snapshot?`, `confirm_advisor?` | 强制独立复核（`author != reviewer`）、简报大小上限（顾问 `<=3KB`）、SHA-256 快照一致性；Claude 复核须显式 `confirm_advisor=true` 且满足额度与 5h 关口配额 |
| 5. 审核结论 | `tribody_submit_review_verdict` | 否 | `task_id`, `verdict`, `feedback`, `review_id?`, `reviewer_role?`, `workspace?`, `receipt_path?` | 记录 `approved` / `changes_requested` / `escalate_advisor`；自动执行 `rework_stop_limit` 熔断；支持提交前校验工作区快照未篡改或验证确定性回执 |
| 5. 回执核验 | `tribody_verify_receipt` | 否 | `action` (`snapshot`/`create`/`verify`), `workspace?`, `task_id?`, `commands?`, `receipt_path?`, `attach_to_task?` | 直接复用 `tribody.verify`，仅允许白名单验证命令，校验前后目录快照一致（`hash_matches_before` & `clean_tree_after`） |
| 6. 任务列表 | `tribody_list_tasks` | 是 | `status?`, `owner?`, `project?`, `workflow_state?`, `limit?` | 按状态/主责/项目/工作流状态筛选任务进度、返工次数、回执验证状态及待拍板事项 |
| 6. 任务详情 | `tribody_get_task` | 是 | `task_id` | 查看完整工作流、子任务、审核记录、会话、派单流水、决策项及 `data/runs/*-receipt.json` |
| 7. 生命周期控制 | `tribody_control_task` | 否 | `task_id`, `action` (`pause`/`resume`/`cancel`/`rework`), `reason?`, `confirm?`, `coordinator_role?` | 安全暂停、恢复、取消（运行中任务需 `confirm=true`）以及受 `rework_stop_limit` 硬限约束的有界返工 |

### 3.3 只读 MCP Resources（低 Token 上下文读取）

| URI | MIME | 说明 |
|---|---|---|
| `tribody://state` | `application/json` | 三体状态总览（额度、可用性、路由建议、任务计数、待决事项、护栏状态） |
| `tribody://strategy` | `application/json` | 当前生效分工策略、`revision` 与可用预设列表 |
| `tribody://quotas` | `application/json` | 实时/缓存额度、忙闲状态、顾问 5h 关口余额与 Codex 隔离标识 |
| `tribody://tasks` | `application/json` | 最近 50 条任务队列及工作流/回执摘要 |

---

## 4. 多智能体安全与防递归护栏 (Hard Safety Guardrails)

1. **防递归与环路拦截 (`evaluate_recursion_guard` + `build_child_guard_env`)**：
   - 通过环境变量 `TRIBODY_MCP_CALL_DEPTH`、`TRIBODY_MCP_MAX_DEPTH`（默认 2，硬上限 4）、`TRIBODY_MCP_LINEAGE`、`TRIBODY_MCP_PARENT_RUN_ID`、`TRIBODY_MCP_CALLER_ROLE` 追踪调用链。
   - 取 `max(env_depth, arg_depth)`，子进程无法通过入参伪造降级深度。
   - 拦截 4 类风险：`recursion_depth_exceeded`（超深）、`self_recursion_blocked`（嵌套自派发）、`recursion_cycle_detected`（A→B→A 环路）、`task_recursion_detected`（同一 `task_id` 嵌套回环）。
   - 启动本地 Worker 子进程时，强制注入递增后的 `TRIBODY_MCP_CALL_DEPTH` 与更新后的 `TRIBODY_MCP_LINEAGE`。
2. **防重复派发 (`idempotency_key` + 活跃去重窗口)**：
   - 确认派发必须提供 `idempotency_key`（映射到调度器 `request_id`），相同键重试幂等返回原任务，绝不重复拉起 Worker。
   - 默认 300s 活跃窗口内，相同 `(title, project, domain, workspace_id)` 以不同键再次派发时抛出 `duplicate_active_dispatch`（除非显式 `allow_duplicate=true`）。
3. **执行确认闸门 (Confirmation Gate)**：
   - `tribody_dispatch_task` 默认 `confirm=false`，仅返回预览计划与 `route_id`，零落盘、零拉起进程。
   - 运行中任务的 `cancel` 操作同样要求 `confirm=true`。
   - Claude (`advisor`) **永不自动执行**：主责为 `advisor` 时路由标记 `blocked=true`，复核需显式 `confirm_advisor=true` 且受简报 `<=3KB`、新鲜度与 5h 关口配额硬约束。
4. **有界返工与熔断 (`rework_stop_limit`)**：
   - `tribody_submit_review_verdict` 与 `tribody_control_task(action="rework")` 均严格校验 `rework_stop_limit`（默认 3），达上限自动进入 `arbitration`（`blocked`）并生成待人类拍板事项。
5. **工作区隔离与真实回执验证**：
   - 任务创建/派发绑定 `workspace_id`；互审与结论提交时若传入不同目录，返回 `workspace_isolation_mismatch`；若审核期间文件被篡改，返回 `snapshot_hash_mismatch`。
   - `tribody_verify_receipt` 仅接受 `DEFAULT_ALLOWED_PREFIXES` 白名单命令，且验证 `hash_matches_before` 与 `clean_tree_after`。

---

## 5. 已完成能力与已知边界 (Completed & Known Limitations)

### 已完成
- 零第三方依赖、跨项目可复用的 3BP MCP stdio 服务端（12 工具 + 4 资源）。
- Codex (`config.toml`) 与 Antigravity (`mcp_config.json`) 一键生成、幂等合并安装器与 `--doctor` 体检。
- 全套安全护栏（防递归深度/环路、幂等去重、确认闸门、有界返工熔断、顾问关口保护、工作区隔离、确定性回执、Codex 额度独立隔离）。
- 首页星盘底部 Gemini/Codex/Claude 彩色小球图例移除（保留 `#quotaGrid` 面板与悬停/点击联动）。

### 已知边界与后续建议
- **并发与后台 Worker 生命周期**：当前 `execute_worker=true` 为同步单阶段执行（与 `tribody/worker.py` 一致，单次最多运行 600s）；长耗时多阶段流水线仍建议结合 `python3 -m tribody worker --steps N` 或后续引入异步作业表与 MCP Progress 通知。
- **Cockpit 实时推送**：当前 MCP 工具与 Cockpit HTTP 服务共享同一 `data_dir` 原子 JSON 文件，Cockpit 通过既有轮询自动反映 MCP 派单与审核状态；后续可按 `FRONTEND_HANDOFF.md` 演进 SSE 增量推送。
- **Windows PATH 与原生可执行文件**：在 Windows 上使用 `execute_worker=true` 调用 `codex` / `agy` 时，需确保原生 `codex.exe` / `agy.exe` 在 `PATH` 中或设置 `TRIBODY_AGY_BIN`（详见 `AGY_TELEMETRY_HANDOFF.md`）。

---

## 6. 自动化测试结果 (Automated Verification Summary)

> 所有测试在隔离临时目录运行，零真实模型调用，零个人路径或隐私泄露。

- `python3 -m unittest discover -s tests -v`：**通过** — 共运行 **133** 项（132 passed，1 skipped：`test_python_resolver_rejects_empty_stubs` 仅桌面 PowerShell CI 执行）；其中 `tests/test_mcp_server.py` 新增 **23/23** 项全部通过（覆盖 MCP 协议生命周期、stdio 异常容错与纯净度、双向派发、防递归/防重/回执绑定/有界返工熔断/顾问关口护栏及 TOML `[[...]]` 幂等合并）。
- `python3 scripts/verify_setup.py`：**通过**（`ok: true`，7/7 项：`health`、`clean_live_workspace`、`demo_isolation_and_satellites`、`live_quota_task_session_dispatch_apis`、`zero_permission_inbox_collector`、`remote_info_lan_metadata`、`cockpit_orbit_widget_pwa_assets`）。
- `python3 scripts/privacy_audit.py`：**通过**（`PRIVACY AUDIT PASSED`，扫描 84 个文件，0 处个人路径/凭证泄露）。
- `python3 scripts/verify_browser.py`：**通过**（15/15 项浏览器功能与首页图例移除验收通过，保留 `#quotaGrid` 联动与 `/orbit` 独立页）。

---

## 7. Codex 真机联调与部署验收清单 (Live Integration Checklist)

Codex 接手后，可按以下最小步骤完成本机真机联调（建议先用临时 `--data-dir` 演练，再切换到正式环境）：

1. **检查安装与配置**：
   - 运行 `python3 -m tribody mcp-install --client all --dry-run` 检查生成的配置路径、`PYTHONPATH` 与 `TRIBODY_HOME`。
   - 运行 `python3 -m tribody mcp-install --client all --apply` 并执行 `python3 -m tribody mcp-install --doctor` 确认 `codex.configured=True` 且 `antigravity.configured=True`。
2. **协议握手冒烟**：
   - 终端执行 `codex mcp list` 与 `agy mcp list`，确认 `tribody` 出现在两端已注册列表。
   - 在 Codex TUI 和 Antigravity 中分别输入 `/mcp`，确认 `tribody` 状态为已连接且显示 12 个工具。
3. **跨项目自然语言发现验证（零写入）**：
   - 切换到**另一个任意非 3BP 项目目录**打开 Codex 或 Antigravity。
   - 用纯自然语言提问：「查看一下当前 Gemini 和 Codex 的额度与忙闲状态，帮我评估下重构认证模块应该怎么分工」。
   - 验证模型无需任何斜杠命令即可自动调用 `tribody_get_status` / `tribody_route_task`。
4. **预演 → 确认派发 → 互审闭环验证**：
   - 确认先调用 `tribody_dispatch_task(confirm=false)` 返回 `route_id` 且未创建任务；确认后再以 `confirm=true` + `idempotency_key` 入队，并在 Cockpit (`python3 -m tribody serve`) 看到任务与星盘连线实时更新。
   - 在另一端（Antigravity 或 Codex）调用 `tribody_verify_receipt` 与 `tribody_submit_review_verdict` 完成跨模型互审闭环。
5. **安全护栏抽检**：
   - 重复提交相同 `idempotency_key` 验证返回 `duplicate: true` 且不重复建单。
   - 测试超过 3KB 的顾问简报或未传 `confirm_advisor=true` 时被准确拦截。
   - 确认 `tribody_get_status` 中 `codex_quota_isolation.inferred_from_antigravity_pool` 始终为 `false`。

## 本机联调修订

- 请用相同工作区、协调角色、任务要求、执行开关与模型参数重新预览。确认时原样携带这些参数、返回的 route_id 和稳定的幂等键。启用 worker 时禁止派给自身。
- MCP 和 HTTP 服务共用数据目录下的 writer.sqlite 做进程间写锁，任务仍存于原 JSON 文件。升级后重启旧服务。Codex 工具超时调整到 660 秒。
- 只在可信项目验证回执。验证会执行项目代码。回执需包含测试命令，例如 python3 -m unittest discover -s tests。自定义输出限于 data/runs 下未占用的 JSON 文件。
- 首页移除星盘图例及额度标题前的小球，保留额度环与星盘联动。全屏星盘仍保留恒星标注。
