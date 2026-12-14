# 3BP

**让 Antigravity 和 Codex 在同一个项目里协作。** 在本地工作台查看任务交给了谁、执行结果是否通过验证，以及 Antigravity 还剩多少额度。

3BP 基于 [AFangTeam/TriBody-Agents](https://github.com/AFangTeam/TriBody-Agents) 独立开发。当前沿用上游的调度流程，接下来要让每个项目都能自己决定谁负责规划、实现和复核。

[快速启动](#快速启动) · [分工示例](#分工示例) · [开发计划](#开发计划) · [上游中文指南](README.zh-CN.md)

![3BP 夜观台展示额度、任务与交接记录，截图使用演示数据](assets/screenshots/3bp.png)

*夜观台演示画面。三颗恒星分别对应 Gemini、Codex 和 Claude，点击恒星可检查任务和额度。*

## 现在可以做什么

- **派发任务**。默认由 Antigravity 中的 Gemini 拆解需求、明确验收条件，再交给 Codex CLI 执行。重大方案分歧可按需请 Claude Opus 评审。
- **跟踪交接**。在任务面板查看进度、派发记录和回执。执行结束后仍需验证，避免把命令退出当成验收通过。
- **查看额度**。可选开启 Antigravity 自动同步，读取额度与忙闲状态。独立 Codex 账号的额度需要单独接入。
- **调整调度规则**。可配置额度阈值、执行命令和顾问介入条件。当前版本仍使用固定的主协调角色。

## 分工示例

假设要给现有项目加一个数据看板。你可能希望 Antigravity 先做页面布局，Codex 同时实现数据接口，最后两边按同一份接口约定检查结果。换到另一个项目，你可能只想让 Codex 审查代码。

下面是 3BP **计划支持**的分工方式，当前版本还不能在面板里直接切换。

| 工作 | 实现方 | 复核重点 |
| --- | --- | --- |
| 页面和交互 | Antigravity | Codex 检查数据绑定、异常状态与测试 |
| 接口和数据处理 | Codex | Antigravity 按页面需求核对字段与边界条件 |
| 集成验收 | 项目指定的协调方 | 汇总改动与测试证据，列出仍需人工判断的问题 |

## 快速启动

需要 Python 3.10 或更高版本。只查看演示界面无需登录模型账号。真实派发需要在本机安装并登录相应的 CLI。

### Windows · PowerShell

```powershell
git clone https://github.com/gentleman224/u87.git
cd u87
.\scripts\setup.cmd
.\scripts\start.cmd
```

### macOS / Linux

```bash
git clone https://github.com/gentleman224/u87.git
cd u87
bash scripts/setup.sh
bash scripts/start.sh
```

服务启动后打开 [中文工作台](http://127.0.0.1:8765/?lang=zh)、[轨道视图](http://127.0.0.1:8765/orbit?lang=zh) 或 [迷你面板](http://127.0.0.1:8765/widget?lang=zh)。只想预览时，将启动命令换成 Windows 的 `scripts\start-demo.cmd` 或 macOS / Linux 的 `bash scripts/start.sh --demo`。

### 预演一次派发

在仓库根目录另开终端，运行以下命令。部分系统需要把 `python` 换成 `python3`。

```bash
python -m tribody probe --json
python -m tribody dispatch --exec codex "检查数据看板的空状态并列出测试建议"
```

看到 `dry_run: true` 表示只生成了执行命令。确认工作目录、任务范围和模型配置后再考虑加上 `--run`。实际执行可能修改文件、向模型服务发送上下文并消耗额度。

个人配置与运行数据保存在 `data/`，默认由 Git 忽略。请勿提交账号凭据、会话记录或私有项目内容。

## 开发计划

[前端交接与接口约定](docs/FRONTEND_HANDOFF.md) · 下一阶段在 `dev/custom-routing` 开发。策略面板中的分工与互审规则目前只保存为浏览器草稿。

1. **按任务分工**。为项目设置默认负责人，按任务类型覆盖，并在派发前展示匹配的规则。
2. **双向派发**。让 Codex 和 Antigravity 都能担任协调方，明确各自可写的文件范围，避免并行覆盖。
3. **交叉复核**。把测试结果、修改范围和待确认问题交给另一方，限制自动返工次数。
4. **策略预设**。保存多套分工方案。在额度不足时提示可用的接替者，交接前明确哪些上下文会被传递。

## 来源与许可

感谢 [AFangTeam](https://github.com/AFangTeam/TriBody-Agents) 发布 TriBody-Agents。3BP 保留原始提交历史和 [MIT 许可证](LICENSE)。上游指南与历史设计文档保留原名。为兼容已有安装，命令仍使用 `python -m tribody`。

[上游英文指南](README.en.md) · [架构说明](docs/ARCHITECTURE.md) · [数据采集说明](docs/TELEMETRY_API.md)
