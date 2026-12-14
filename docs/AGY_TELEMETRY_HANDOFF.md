# Antigravity Telemetry & CLI Adapter Handoff (`AGY_TELEMETRY_HANDOFF.md`)

> 面向 Codex 集成的 Antigravity (`agy`) 适配器、额度采集与会话忙闲状态交接文档。
> Branch: `feat/agy-telemetry` (base: `origin/main` @ `3abf0b6`)

---

## 1. 变更范围与隔离边界 (Scope & Boundaries)

本次变更严格限定在 Antigravity 适配器、额度采集、本地只读活动检测、对应单测与本文档，不触碰调度/路由/执行器/服务端/前端：

| 文件 | 状态 | 职责 |
|---|---|---|
| `tribody/agy_adapter.py` | 新增 | 跨平台 `agy` 路径发现、Windows `.cmd`/`.bat` 安全封装、统一模型 ID 分类/标准化、`build_gemini_argv` |
| `tribody/agy_usage.py` | 更新 | 接入 `agy_adapter` 路径解析与池分类、强化 `reset_time` 过期/纳秒时间/有限数值校验、保留 `_find_agy` 与 `parse_agy_usage` 向后兼容 |
| `tribody/antigravity.py` | 更新 | 统一角色映射（严格排除独立 Codex / Claude Code）、强化 150s 过期与时钟偏移校验、向 `antigravity` 状态透传 `role_activity` |
| `tribody/activity.py` | 更新 | 复用 `agy_adapter.classify_model_family`、支持 Windows/Unix 多目录发现、强化运行/空闲/过期状态判定与 `role_activity_states` 导出 |
| `tests/test_agy_adapter.py` | 新增 | 覆盖 Windows 新旧终端 PATH、`.cmd` 注入防护、模型分类、Codex 隔离、`build_gemini_argv` 边界 |
| `tests/test_agy_usage.py` | 更新 | 新增现代 Gemini 桶识别、过期 `reset_time` 跳过/降级、Codex 不推断、Windows `.cmd` 封装测试 |
| `tests/test_antigravity.py` | 更新 | 新增独立 Codex 隔离、150s/5s 边界、忙闲状态透传与异常清洗测试 |
| `tests/test_activity.py` | 更新 | 新增现代 Gemini ID、忙闲过期、Windows 路径、锁库/缺列/schema 变体、Codex 不归属测试 |
| `docs/AGY_TELEMETRY_HANDOFF.md` | 新增 | 本文档（Codex 接入交接规范） |

严格未修改：`routing.py`、`executor.py`、`server.py`、`store.py`、`config.py`、`orbit.py`、`__main__.py`、`web/*`。

---

## 2. Codex 核心接口规范 (Core API Contracts)

### 2.1 `build_gemini_argv(model, reviewing, prompt)`

位置：`tribody/agy_adapter.py`

```python
def build_gemini_argv(
    model: str,
    reviewing: bool,
    prompt: str,
    *,
    agy_bin: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    is_windows: bool | None = None,
) -> list[str]:
```

**调用方式（可直接 3 参位置/关键字调用，零 `shell=True`）：**

```python
import subprocess
from tribody.agy_adapter import build_gemini_argv

argv = build_gemini_argv("gemini-4-neon", True, "Review tribody/agy_adapter.py")
proc = subprocess.run(argv, shell=False, stdin=subprocess.DEVNULL, capture_output=True, text=True)
```

**参数与返回语义：**

- **`model: str`**：
  - 经 `normalize_gemini_model_id(model)` 校验并标准化为合法 Gemini 模型标识（详见第 4 节）。
  - 拒绝空字符串、非字符串、以 `-` 开头的 flag 注入、控制字符/换行/NUL、Shell 元字符，以及任何非 Gemini 模型（如 `claude-*`、`gpt-*`、`codex`、`Orchestrator (Claude)`），统一抛出 `ValueError`。
- **`reviewing: bool`**（严格要求 `isinstance(reviewing, bool)`，非 `bool` 抛 `ValueError`）：
  - `reviewing=True` → 注入 `--mode=plan`（只读审阅/分析模式，仅检索和读取，不改写工作区文件）。
  - `reviewing=False` → 注入 `--mode=auto`（无头自动执行模式；在无沙箱环境下 `agy` 会自动回退到 `default`）。
- **`prompt: str`**：
  - 必须为非空字符串（去除空白后非空）且不含 `\x00`，否则抛 `ValueError`。
  - 使用单参数绑定格式 `--prompt=<prompt>`（绝不拆分为 `["-p", prompt]`），并前置 `--disable-slash-commands`：
    - 即使 `prompt` 以 `-` / `--dangerously-skip-permissions` 开头，也不会被解析为额外 CLI 选项。
    - 即使 `prompt` 以 `/` 开头（如 `/logout`），也不会触发交互式斜杠命令或 skill 展开。
    - 在原生可执行文件（`agy` / `agy.exe`）下配合 `shell=False`，换行、引号、`$()`、管道、中文等任意字符均安全透传。
- **可执行文件解析与回退**：
  - 若显式传入 `agy_bin`：校验非空、非 `-` 开头、无控制字符后使用。
  - 若未传 `agy_bin`：调用 `find_agy(env=env, cwd=cwd, is_windows=is_windows)` 解析绝对路径；若本机未安装 `agy`，优雅回退为 `"agy"`（POSIX）或 `"agy.exe"`（Windows），便于 dry-run 与静态测试。
- **返回格式（原生可执行文件）**：
  ```python
  [
      "<resolved_agy_binary>",
      "--model=<normalized_gemini_model>",
      "--mode=plan",               # reviewing=True；False 时为 --mode=auto
      "--disable-slash-commands",
      "--prompt=<prompt>",
  ]
  ```
- **Windows `.cmd`/`.bat` 防注入保护（BatBadBut 防护）**：
  - 若解析到 `.cmd`/`.bat` 启动脚本，经 `wrap_command_argv` 封装为 `[COMSPEC, "/d", "/c", "<script.cmd>", ...]`。
  - 若脚本路径或任意参数包含 `cmd.exe` 元字符（`&`, `|`, `<`, `>`, `^`, `%`, `!`, `"`, `(`, `)`, `\r`, `\n`, `\x00`），立即抛出 `ValueError`，提示将 `TRIBODY_AGY_BIN` 指向原生 `agy.exe`，杜绝批处理命令注入。

### 2.2 适配器辅助函数 (`tribody/agy_adapter.py`)

| 函数 | 签名 | 说明 |
|---|---|---|
| `find_agy` | `find_agy(*, env=None, cwd=None, is_windows=None, allow_wrappers=True, allow_where_fallback=True) -> Path \| None` | 跨平台安全查找 `agy`，拒绝隐式当前目录劫持 |
| `wrap_command_argv` | `wrap_command_argv(binary, args, *, is_windows=None, env=None) -> list[str]` | 返回 `shell=False` 安全 argv，自动封装 Windows `.cmd`/`.bat` 并拦截不安全字符 |
| `is_windows_batch_script` | `is_windows_batch_script(binary) -> bool` | 判断路径是否为 `.cmd` / `.bat` |
| `classify_model_family` / `classify_model` | `classify_model_family(raw: str \| bytes \| None) -> str \| None` | 单一事实源：返回 `"gemini"` / `"claude"` / `None` |
| `model_pool_for_family` | `model_pool_for_family(family: str \| None) -> str \| None` | `"gemini" -> "gemini"`，`"claude" -> "claude_gpt"`，其余 `None` |
| `classify_usage_pool` | `classify_usage_pool(bucket_id=None, group_name=None) -> tuple[str, str] \| None` | 将 `agy usage --json` 桶/分组映射为 `(role_key, pool_name)` |
| `classify_provider_role` | `classify_provider_role(provider: str \| None) -> str \| None` | 将 TriBody 角色 `provider` 标签映射为 Antigravity 家族，严格排除 Codex/Claude Code |
| `normalize_gemini_model_id` | `normalize_gemini_model_id(model: str) -> str` | 校验并标准化 Gemini 模型 ID，非法/非 Gemini 抛 `ValueError` |

### 2.3 额度采集与快照接口 (`tribody/agy_usage.py` & `tribody/antigravity.py`)

- **`tribody.agy_usage._find_agy() -> Path | None`**：保持零参兼容，内部委托 `find_agy(cwd=Path.cwd())`。
- **`tribody.agy_usage.parse_agy_usage(payload, *, now=None) -> dict[str, Any]`**：
  - 兼容原单参调用，新增可选 `now` 供确定性单测。
  - 返回 `{"status": "ok" | "partial" | "expired" | "invalid_response", "quotas": {...}}`。
  - 每池取 5h 与 7d 中剩余比例更紧的窗口（四舍五入前比较，相等时优先 5h）。
- **`tribody.agy_usage.fetch_agy_usage(timeout=20.0) -> dict[str, Any]`**：
  - 仅透传白名单 OS 环境变量（大小写不敏感匹配，包含 `COMSPEC`/`PATHEXT`/`LOCALAPPDATA` 等），绝不转发 `GEMINI_API_KEY`、`OPENAI_API_KEY`、`ANTIGRAVITY_CONVERSATION_ID` 等凭据。
  - 经 `wrap_command_argv` 以 `shell=False` 执行 `usage --json`。
- **`tribody.antigravity.usage_snapshot(data_dir, config, manual, *, now=None) -> tuple[dict, dict]`**：
  - 保持 `(data_dir, config, manual)` 向后兼容，不改写 `data/quotas.json` 手动账本。
  - 返回的 `info` 保持 `enabled`, `roles`, `quota_status`, `activity_status`, `unattributed`，并新增 `role_activity: dict[str, str]`（映射各追踪角色到 `"running" | "idle" | "unknown"`）。
- **`tribody.antigravity.is_quota_reading_fresh(row, *, now=None, max_age_seconds=150, max_future_skew_seconds=5) -> bool`**：
  - 统一校验时间戳新鲜度、未来偏移、未过期 `resets_at`、以及有限 `[0, 100]` 数值。
- **`tribody.antigravity.AntigravityMonitor.sessions(info)`**：
  - 保持 1 秒节流缓存与无参 `collect_activity()` 调用兼容；清洗非预期活动字段，同步更新 `info["activity_status"]`、`info["unattributed"]` 与 `info["role_activity"]`。

### 2.4 本地只读活动接口 (`tribody/activity.py`)

- **`collect_activity(*, home=None, now_ts=None, fresh_seconds=300, env=None, is_windows=None, include_role_states=False) -> dict[str, Any]`**：
  - 默认严格保持 3 键返回 `{"sessions": [...], "unattributed": int, "status": "ok" | "partial" | "unavailable"}`（`include_role_states=True` 时额外附带 `role_states`）。
  - 全程 `mode=ro` + `PRAGMA query_only = ON` 只读 SQLite，跳过对话标题/正文/提示词字段。
- **`discover_activity_dirs(*, home=None, env=None, is_windows=None) -> list[Path]`**：
  - 覆盖 `~/.gemini/antigravity`、`~/.gemini/antigravity-cli` 及 Windows `%USERPROFILE%\.gemini\...` / `%LOCALAPPDATA%\...`，桌面目录在前、CLI 目录在后（重叠时 CLI 状态优先）。
- **`role_activity_states(sample, roles=None) -> dict[str, str]`**：
  - 从任意 `collect_activity()` 结果（含旧版 3 键 mock）推导每个家族或每个 TriBody 角色的 `"running" | "idle" | "unknown"` 状态。

---

## 3. Windows 新旧终端 PATH 查找顺序 (Windows PATH Resolution)

针对 Windows 旧版 `cmd.exe`、PowerShell 与 Git Bash/MSYS2 之间 `PATH` 未刷新、大小写键（`Path` vs `PATH`）、引号包裹、`/c/...` 路径格式与 `.cmd` 垫片差异，`find_agy()` 按以下严格优先级解析：

1. **显式环境变量 `TRIBODY_AGY_BIN`**（最高优先级，且严格不回退）：
   - 必须为绝对路径、无控制字符；Windows 须为 `.exe`（或允许 wrapper 时 `.cmd`/`.bat`）。
   - 允许显式指向当前目录；若配置了但无效或不存在，直接返回 `None`，绝不静默回退到其他二进制。
2. **原生可执行文件优先扫描 `PATH` / `Path`**：
   - 自动剥离外层引号、忽略空项与相对路径（`.` / `./` / `bin`）、转换 Git Bash `/c/...` 为 `C:\...`、排除与 `cwd` 相同的目录（防隐式当前目录劫持）。
   - Windows 先在所有 `PATH` 目录寻找原生 `agy.exe`，即使 `.cmd` 排在前面也优先选用 `.exe`。
3. **Windows 常见安装目录补偿扫描（原生 `agy.exe`）**（解决旧终端未重启导致 `PATH` 过期问题）：
   - `%LOCALAPPDATA%\Programs\Antigravity\bin`、`%LOCALAPPDATA%\Programs\Antigravity`
   - `%LOCALAPPDATA%\Antigravity\bin`、`%LOCALAPPDATA%\Antigravity`
   - `%LOCALAPPDATA%\Google\Antigravity\bin`、`%LOCALAPPDATA%\Google\Antigravity`
   - `%LOCALAPPDATA%\Microsoft\WinGet\Links`
   - `%ProgramFiles%\Antigravity\bin`、`%ProgramFiles%\Antigravity`、`%ProgramFiles%\Google\Antigravity\bin`
   - `%ProgramFiles(x86)%\Antigravity\bin`、`%ProgramFiles(x86)%\Antigravity`
   - `%USERPROFILE%\.antigravity\bin`、`%USERPROFILE%\.local\bin`、`%USERPROFILE%\scoop\shims`
   - `%APPDATA%\npm`
4. **Windows `.cmd`/`.bat` 启动脚本回退**（仅 `allow_wrappers=True` 且未找到 `.exe` 时）：
   - 先扫 `PATH`，再扫 `%APPDATA%\npm`、`%LOCALAPPDATA%\Microsoft\WinGet\Links`、`%USERPROFILE%\scoop\shims` 等目录。
5. **`shutil.which` + Windows `where.exe` 兜底**（2s 超时、`shell=False`）：
   - 同样过滤 `cwd` 命中，并优先 `.exe` 再选 `.cmd`/`.bat`。

---

## 4. Gemini 模型 ID 识别与标准化规则 (Model Taxonomy)

所有模块共享 `tribody/agy_adapter.py` 中的 `classify_model_family`：

- **Gemini 家族 (`"gemini"` → 池 `"gemini"`)**：
  - 2.x / 3.x / 4.x 标识符与展示名：`gemini-4-neon`、`gemini-4-neon-xhigh`、`gemini-4-carbon`、`gemini-4-hydrogen`、`gemini-4-argon`、`gemini-3.8-flash`、`gemini-3.1-pro`、`gemini-2.5-pro`、`Gemini 4 Neon (High)`、`Gemini 4 Hydrogen Extra` 等。
  - 命名空间前缀自动剥离：`models/`、`google/`、`vertex/`、`vertexai/`、`vertex-ai/`、`antigravity/`、`MODEL_`。
  - Antigravity 短代号：`neon`、`carbon`、`hydrogen`、`argon`（支持 `-low/-medium/-high/-xhigh/-extra` 后缀；不误匹配 `neon-postgres`）。
  - Orchestrator：`gemini-pro-orchestrator`、`Orchestrator`、`Orchestrator (Neon|Carbon|Argon|Hydrogen)`。
- **Antigravity Claude 家族 (`"claude"` → 池 `"claude_gpt"`)**：
  - `claude-*`、`claude_*`、`anthropic/claude-*`、`MODEL_CLAUDE_*`、`Claude Opus/Sonnet/Haiku`、`opus-*`/`sonnet-*`/`haiku-*`、`Orchestrator (Claude|Opus|Sonnet)`。
- **CLI 标准化 (`normalize_gemini_model_id`)**：
  - `"Gemini 4 Neon (High)"` → `"gemini-4-neon-high"`
  - `"Gemini 4 Hydrogen Extra"` → `"gemini-4-hydrogen-xhigh"`
  - `"neon"` → `"gemini-4-neon"`
  - `"Orchestrator"` → `"gemini-pro-orchestrator"`
  - `"Orchestrator (Neon)"` → `"Orchestrator (Neon)"`（精确白名单，非 Gemini planner 一律拒绝）
  - `"models/gemini-3.8-flash"` → `"gemini-3.8-flash"`

---

## 5. 额度过期与忙闲语义 (Quota Expiry & Busy/Idle Semantics)

### 5.1 额度新鲜度与过期判定

- **解析阶段 (`parse_agy_usage`)**：
  - 支持 Go 风格 1–9 位小数秒时间戳（如 `.12345Z`、`.123456789+08:00`），忽略 `0001-01-01` 哨兵值与无时区时间。
  - 若某桶的 `reset_time <= now`，自动跳过该已过期桶，保留同池未过期的另一窗口（例如 5h 窗口已重置而 7d 仍有效）；若全部桶均已过期，返回 `status="expired"` 且 `quotas={}`。
  - 拒绝 `bool`、`NaN`、`Inf` 或超出 `[0, 1]` 的 `remaining_fraction`。
- **快照叠加阶段 (`usage_snapshot` / `is_quota_reading_fresh`)**：
  - 快照超过 **`150s`**（`MAX_AGE_SECONDS = 150`）或领先本机时钟超过 **`5s`**（`MAX_FUTURE_SKEW_SECONDS = 5`）一律视为失效。
  - `resets_at` 若存在且 `<= now`（或格式损坏），视为过期。
  - 失效/过期角色的 `remaining_pct` 置为 `None`、`window_label="unknown"`，绝不回退显示旧手动账本中的伪满额数据；全部映射池失效时 `quota_status="unavailable"`。

### 5.2 忙闲状态与过期判定

- **活跃窗口**：默认 `fresh_seconds = 300`（5 分钟），允许最多 5 秒未来时钟偏移；超时/被杀（`killed != 0`）/终态（`IDLE`, `DONE`, `COMPLETED`, `STOPPED`, `CANCELED`, `FAILED`, `WAITING_FOR_USER`, `PAUSED` 等）会话自动退出运行态，不会永久卡在 `running`。
- **双端重叠权威**：Desktop 与 CLI 索引同时存在同一 `conversation_id` 时，CLI 索引与元数据覆盖 Desktop 镜像。
- **单角色状态 (`role_activity`)**：
  - `"running"`：该角色对应的模型家族存在至少一个有效、未过期的运行中会话。
  - `"idle"`：`activity_status == "ok"` 且 `unattributed == 0` 且无运行会话（看板上旧的 open task card 不会让已追踪星球保持忙碌）。
  - `"unknown"`：`activity_status` 为 `"partial"`/`"unavailable"`，或存在 `unattributed > 0`（模型未落盘/不可识别/锁库等）。

---

## 6. Codex 独立隔离保证 (Codex Non-Inference Guarantee)

Antigravity 内部将第三方模型（Claude 与部分 GPT）归入共享的 `claude_gpt` 池（桶 ID 为 `3p-5h` / `3p-weekly`）。本实现在全部 4 层强制保证**独立 Codex CLI 绝不从 Antigravity 的 `claude_gpt` 池推断额度或活跃度**：

1. **`classify_model_family`（活动归属层）**：显式排除 `codex*`、`openai*`、`chatgpt*`、`gpt*`、`o1*`/`o3*`/`o4*`、`astra*`、`sol*`、`claude-code`、`3p-*`，统一返回 `None`（不归属到 Gemini 或 Claude）。
2. **`classify_usage_pool`（用量解析层）**：仅将 `3p-*` / `claude-*` / `"Claude and GPT models"` 映射到 `("claude", "claude_gpt")`；独立 `codex-*` / `gpt-*` / `"Codex CLI"` / `"OpenAI"` 桶直接忽略，返回 `None`。
3. **`classify_provider_role` & `mapped_roles`（角色映射层）**：`provider` 为 `Codex`、`Codex CLI`、`OpenAI`、`GPT-6.3 Astra`、`GPT-6 Sol`、`Claude Code` 的角色一律不被映射到 Antigravity。
4. **`usage_snapshot` & `AntigravityMonitor.sessions`（快照透传层）**：未映射角色（如默认 `executor` = Codex）始终保留自身 `quotas.json` 与独立 Codex 采集数据，绝不被 `agy_usage` 覆盖，也不出现在 `antigravity.role_activity` 中。

---

## 7. 验证与测试结果 (Verification & Test Results)

> 所有验证均基于本地只读检查与模拟/Mock 数据完成，零真实模型调用，零个人路径或隐私泄露。

- **`python3 -m unittest discover -s tests -v`**：**85 ran, 84 passed, 1 skipped**（1 项为 PowerShell 专用测试，在桌面 CI 运行）。
  - Antigravity 专项单测：**49/49 OK**（`tests/test_agy_adapter.py`: 15、`tests/test_agy_usage.py`: 9、`tests/test_antigravity.py`: 10、`tests/test_activity.py`: 15）。
- **`python3 scripts/verify_setup.py`**：**PASSED**（`ok: true`，全部 7 项健康/隔离/API/资源检查通过）。
- **`python3 scripts/privacy_audit.py`**：**PASSED**（73 files scanned, 0 leaks found）。
- **`git diff --check`**：**PASSED**（0 whitespace/EOF 告警）。
- **本地只读 smoke check**（`python3 -m tribody probe --json`、`build_gemini_argv` 与模拟 `usage_snapshot` 导入调用）：**PASSED**（零真实 LLM 执行）。
