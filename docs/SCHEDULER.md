# 3BP 本地调度器

在仓库根目录运行 `python -m tribody serve`。下面的命令连接同一台机器的服务，默认端口 8765，可用 `--port` 指定其他端口。一个数据目录只运行一个服务进程。演示模式及局域网客户端不能操作调度器。

## 从预演到审核

以下 PowerShell 示例只会预演和入队，不会启动模型。

```powershell
$plan = python -m tribody schedule multi_file_engineering "补充空状态测试" --project demo-app | ConvertFrom-Json
$plan.route
```

检查主责、审核者、配置模型、额度来源和降级原因。确认分工后执行下面的命令。重试同一请求时沿用原来的请求编号，新任务换一个编号。

```powershell
$queued = python -m tribody schedule multi_file_engineering "补充空状态测试" --project demo-app --confirm $plan.route.route_id --request-id test-001 | ConvertFrom-Json
$queued.task.task_id
```

默认工程主责为 Codex。进入目标仓库，确保能导入 3BP 模块，或从 3BP 目录用 `--workspace` 指定目标。以下命令仅检查执行计划。

```powershell
python -m tribody worker $queued.task.task_id --role executor --workspace .
```

检查输出中的目录、模型、任务摘要和命令。在同一命令末尾追加 `--run --ticket <预演返回的ticket>` 才会真实调用模型，可能修改工作区、发送上下文并消耗配额。一次执行只处理一个任务阶段。原有 `dispatch` 命令不会进入新队列。

- Gemini 使用 `--role hub --model <本机可用的Gemini模型ID>`，通过 agy 的沙箱和单次打印模式运行。模型显示名不一定是可调用 ID。Windows 需在新终端使用更新后的用户 PATH，或指定 TRIBODY_AGY_BIN。
- Codex 使用 `--role executor`，默认跟随 CLI 配置，也可显式传 `--model`。Windows 需原生 codex.exe。工作阶段使用 workspace-write，复核阶段使用 read-only。服务不接受客户端传入命令或工作目录。
- 主责完成后，使用同一任务号、同一工作区、另一角色重新预演和执行。审核输入含任务、简报、返工反馈与快照。审核前后均对照原快照，范围沿用 verify.snapshot_hash 的排除规则。结果只接受带 verdict 和 feedback 的 JSON。角色独立性由本机工作流检查，未对提供者身份作远程认证。
- approved 完成任务，changes_requested 返回主责，达到上限或 escalate_advisor 暂停并生成待决事项。仲裁由人工处理，不自动调用 Claude。审核通过不等于独立测试已通过，receipt_verified 不会因收到摘要或哈希自动置真。
- 工作进程异常可重新预演。若进程被强制终止，先确认旧进程已退出，再用 GET /api/state 中对应的 task_id 和 workflow.run 向 POST /api/scheduler/finish 提交 success=false，释放占用。运行中不要切换演示模式。不同任务共享同一目录时请串行执行。

## 接口

使用本机同源 JSON。参数错误返回 400，非本机或演示模式返回 403，过期预演、重复结论和状态冲突返回 409。

| 路径 | 行为 |
| --- | --- |
| GET /api/strategy | 返回 v1 策略、project 和 revision。可用 ?project=项目名 读取覆盖矩阵。GET /api/state 的 strategy 为全局策略。 |
| POST /api/strategy | 原样回传修改后的策略。带 revision 时校验版本。兼容现有无版本客户端，后写覆盖。default 为全局，其他项目仅覆盖领域矩阵。额度阈值和互审规则全局共享。 |
| POST /api/scheduler/route | 输入 domain、title、project、size（small/medium/large）、priority（low/normal/high/critical）。返回 route_id 和分配依据。 |
| POST /api/scheduler/dispatch | 默认只预演。用相同输入加 confirm=true、route_id 和唯一 request_id 入队。重复请求不会生成第二份任务。 |
| POST /api/scheduler/claim、finish | 由本机 worker 预演、独占领取、提交结果。进程只由本机命令启动。 |
| GET /api/reviews | 可用 ?task_id=任务号 筛选。 |
| POST /api/reviews | 外部完成的任务可提交 task_id、author_role、reviewer_role、brief、receipt_hash。哈希格式为 sha256 加冒号和 64 位小写十六进制数。 |
| POST /api/reviews/verdict | 提交 task_id、review_id、reviewer_role、verdict、feedback。关闭交叉审核时，人工确认需提交 task_id、receipt_hash、approved 结论和反馈。 |

默认规划与视觉由 Gemini 主责，工程与测试由 Codex 主责，双方互审。critical 强制独立审核。额度不足时优先用有额度的另一方，未知额度会明确标记，大任务优先使用额度已知的角色。复核者额度低时等待恢复。独立 Codex 额度不从 Antigravity 共享池推算。

Claude 主责仅提供人工决策提示。Claude 复核仅允许视觉、架构分歧或返工仲裁。在 /api/reviews 中显式提交 confirm_advisor=true，服务会检查新鲜额度、摘要大小与关口余额。已执行任务须使用 workflow 中原简报和哈希。此步骤只登记人工顾问请求，不会启动 Claude。

当前前端仍从浏览器草稿初始化。保存后以 GET /api/strategy 为准。旧节省额度预设的规划自审行会迁移给 Codex。其他自审会在启用独立审核时被拒绝。调度器使用本机可信客户端模型，任务标题和遥测会出现在现有监控界面，勿放入凭据或私密内容。

## 验收

运行 `python -m unittest discover -s tests -p test_scheduler.py`。测试使用临时数据、回环 HTTP 服务和替代 CLI 的 Python 子进程，不消耗模型配额。
