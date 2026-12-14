# 3BP · 夜观 Night Observatory v2 前端交接

产品名统一为 3BP。保留 Python 模块名、环境变量、本地存储键与 API 请求头，现有安装无需迁移。下一阶段从 `dev/custom-routing` 开始，先用模拟派发验证项目策略和互审规则。建议由 Gemini 与 Codex 分担规划、实现和复核，Claude 仅按需参与审美评审。

原开发分支 `draft/v2-night-observatory`，起点 `aabb3e2`。本轮完成浏览器端收尾，未修改调度器或服务端存储。视觉依据见 [夜观蓝图](V2_NIGHT_OBSERVATORY_BLUEPRINT.md)。[草稿交接](V2_DRAFT_HANDOFF_FOR_GPT.md) 是动工前的记录，其中样式和小窗两项已完成。

## 1. 查看与复验

从仓库根目录执行 `python3 -m tribody serve --demo`。使用单独的临时数据目录和空闲端口，避免更改已有的工作环境。Windows 上可用相同环境中的 `python`。服务由 Python 直接托管静态文件，前端无打包步骤。字体加载失败时回退到系统字体。

- 首页切换明暗，检查亮色纸面内的夜空和暗色底部渐隐。悬停三列额度读数检查对应星体，点击星体查看详情。演示数据仅用于展示。
- 在 `/orbit` 先观察近距掠过，再切到恒纪元。旧尾迹会逐渐退去。点击重置直接查看预热后的 8 字轨道，按需打开等势线。右侧遥测栏不应挡住标签。
- 在协同策略页修改主责、互审或滑块，展开契约并跨过一次轮询。修改值、展开状态及焦点应保留。保存后注意区分本机阈值与浏览器草稿。
- `/widget` 显示三个读数、待拍板事项和任务进度。演示模式下有独立 DEMO 标记。

## 2. 模块与边界

| 文件 | 维护要点 |
|---|---|
| `web/styles.css`、`web/index.html` | 56px 顶栏、全宽夜空、地平线下三列额度、8/4 任务与日志。空拍板区按 data-empty 折叠。深空区域独立定义墨色对比，不能继承纸面前景色。 |
| `web/physics.js` | 混沌轨道使用软化引力和自适应 RK4。进入恒纪元时独立积分等质量参考轨道，使用三次 Hermite 偏移衔接原位置和速度，1.35 个模拟时间单位后完全跟随参考轨道。每周期重新锚定相位，保留余步，避免任意近距初态进入牛顿奇点。连珠模式为受控编排。 |
| `web/orbit.js`、`web/orbit.html` | Canvas 2D 投影、720 点尾迹、引力丝、光子交接与透明 DOM 标签。相机按可用天区构图，预留右栏后再应用手动缩放。恒星、等势线和尾迹必须共享投影。 |
| `web/cockpit.js`、`web/widget.*`、`web/i18n.js` | 状态轮询、图表、快捷键、小窗与双语提示。进度为 0 时保持 0。保留页面隐藏、失焦降频及 IntersectionObserver 逻辑。 |
| `web/strategy.js` | 四预设、五领域矩阵、五个滑块、可折叠契约。轮询只在初始化、权限或角色变化时重建表单，语言切换和主动选预设也会重绘。互审说明是规划示意，实际选项以 JSON 为准。 |
| `web/api-client.js` | 保存时快照策略并尝试 POST /api/strategy。仅在 404 时回退，浏览器保存完整草稿，POST /api/config 写入支持的阈值。当前版本不会按矩阵自动派单。 |

三个默认角色的光谱色依次为 `#7EA4FF`、`#5ED6B2`、`#FFA45E`。角色 ID 与模型名称分开处理，保留旧配色映射。节点按钮不要设置背景滤镜或隐藏 small 活动文本。保留 hidden 规则、焦点样式、命令面板、页签及快捷键。

## 3. 后端接口需求与扩展契约（供 Codex 接手）

### 3.1 现有已对接接口（保持向后兼容）
以下为原有服务端接口。下节为设计契约，当前实现和限制见[调度器说明](SCHEDULER.md)。
- 读接口：`GET /api/health`、`GET /api/state`、`GET /api/orbit`、`GET /api/tokens?days=N`、`GET /api/remote-info`、`GET /api/config`
- 写接口：`POST /api/demo/toggle`、`POST /api/antigravity`（需 `X-TriBody-Local: 1`）、`POST /api/config`、`POST /api/quotas`、`POST /api/tasks`、`POST /api/tasks/update`、`POST /api/decisions`、`POST /api/decisions/resolve`、`POST /api/sessions`、`POST /api/dispatches`、`POST /api/gates/reserve`、`POST /api/tokens`

### 3.2 建议 Codex 新增的后端接口与数据结构

#### A. 自定义分工策略引擎（优先级 P0）
前端 `web/api-client.js` 已内置探测 `POST /api/strategy`。建议 Codex 实现：

- **`GET /api/strategy`** — 返回当前生效的分工策略（存储于 `data/strategy.json` 或合并进 `data/config.json` 的 `strategy` 字段）。
- **`POST /api/strategy`** — 校验并持久化策略，同时联动更新路由阈值配置；并在 `GET /api/state` 响应中透传 `strategy` 字段。

**标准策略 Payload（与 `web/api-client.js` 中 `DEFAULT_STRATEGY` 一致）：**
```json
{
  "schema_version": 1,
  "preset": "balanced_three_body",
  "division_matrix": {
    "architecture_planning":   { "primary": "hub",      "reviewer": "advisor" },
    "visual_aesthetic_design": { "primary": "advisor",  "reviewer": "hub" },
    "multi_file_engineering":  { "primary": "executor", "reviewer": "hub" },
    "test_and_verification":   { "primary": "executor", "reviewer": "hub" },
    "rework_arbitration":      { "primary": "advisor",  "reviewer": "hub" }
  },
  "mutual_review": {
    "require_receipt_hash": true,
    "rework_stop_limit": 3,
    "advisor_brief_max_kb": 3,
    "cross_audit_enabled": true
  },
  "thresholds": {
    "hub_thin_threshold_pct": 30,
    "executor_recovery_threshold_pct": 20,
    "advisor_breaker_threshold_pct": 30,
    "advisor_5h_gate_limit": 3
  }
}
```

#### B. 跨模型相互审核闭环（优先级 P0）
支持 Gemini、Claude、Codex 之间结构化的相互审核：
- **`POST /api/reviews`** — 为指定 `task_id` 发起互审请求：
  ```json
  {
    "task_id": "T-042",
    "author_role": "executor",
    "reviewer_role": "hub",
    "review_type": "receipt_verify",
    "brief": "<=3KB 摘要或回执说明",
    "receipt_hash": "sha256:..."
  }
  ```
- **`POST /api/reviews/verdict`** — 提交审核结论（`approved` / `changes_requested` / `escalate_advisor`）：
  - 若 `changes_requested`，自动递增任务 `rework_count` 并写入 `dispatches` 反向光流；
  - 若 `rework_count >= strategy.mutual_review.rework_stop_limit`，自动触发熔断并建议/路由至 `advisor` 仲裁。
- **在 `orbit.links[]` 中新增 `kind: "review"` 支持**：前端需要把该事件映射到有方向的单光子交接并验证抵达反馈。

#### C. 策略驱动的任务调度器（优先级 P1）
- **`POST /api/scheduler/route`** — 输入任务领域（`domain`）、预估体量与优先级（`priority`），结合当前 `strategy.division_matrix`、实时三体剩余额度与熔断阈值，返回推荐的 `primary`、`reviewer`、`track`、是否需预扣顾问关口及解释文案（`reason_zh` / `reason_en`）。
- **`POST /api/scheduler/dispatch`** — 依据路由结果创建任务、生成单轴任务单、触发对应执行器（如 Codex CLI / 异步 Worker），并自动写入 `sessions` 与 `dispatches` 遥测，让 3D 星盘上的卫星与潮汐桥实时亮起。

#### D. 额度采集与实时推送增强（优先级 P2）
- **统一额度采集器插件架构**：在现有 Antigravity `agy usage` 之外，为 Codex / Claude / 自定义脚本提供统一的周期性额度与燃烧速率估算接口（写入 `quotas` 并在 `orbit.nodes[]` 暴露 `burn_rate_pct_per_h`、`eta_minutes`、`resets_at`）。
- **可选 SSE 推送（`GET /api/stream`）**：当前前端通过 `2s–5s` 轮询获取状态。Codex 后续可新增 Server-Sent Events 推送增量事件（任务状态变更、新派单光流、审核结论），前端只需在 `web/api-client.js` 中接入即可零侵入升级。
- **可选星盘物理提示字段**：在 `orbit.nodes[]` 中可选透传 `load_score`（0–1）或 `review_pending_count`，前端物理引擎可进一步用来调节引力质量与日冕活跃度。

---

## 4. 本轮验收

Windows、Python 3.14、Playwright Chromium，使用隔离的本地演示服务。桌面首页与策略页按 1440 × 960、星盘按 1440 × 900、设备像素比 2 截图。检查了暗色首页、纸面孔径、多个连续帧、8 字轨道、等势线、用量图表与小窗。截图像素比与 Canvas 内部渲染上限不同。没有进行独显帧率基准或真实账号派单。

- `python3 -m unittest discover -s tests` 覆盖 57 项单测，包括 Canvas 性能约束。
- `python3 scripts/verify_setup.py` 验证服务、数据隔离和静态资源。
- `python3 scripts/privacy_audit.py` 扫描受跟踪文件。
- `python3 scripts/verify_browser.py` 保留原有 13 项，新增策略草稿刷新和多相位恒纪元捕获，共 15 项。另对独立页断言无横纵滚动。未安装的浏览器由脚本标为跳过。

## 5. 原始后端接手计划（历史记录）

1. **策略持久化**。先在服务端校验 schema、角色、阈值和只读权限，隔离演示数据。适配器目前从浏览器键 `tribody-division-strategy-v1` 加载矩阵，再用服务器配置覆盖阈值。接入服务端后需优先读取已生效策略，处理版本冲突并保留未保存草稿。建议验证刷新、跨浏览器读取、拒绝非法策略和非 404 错误不回退。
2. **调度预演**。用同一策略版本输出主责、审核者、额度来源、降级理由及实际模型。若要求独立审核，拒绝把同一实现者当作审核者。预设中的自审行需迁移。Claude 额度不足或未知时保留人工决策，独立 Codex 额度不能由 Antigravity 共享池推断。
3. **执行与互审**。确认预演后再接执行器，记录实际回执、验收证据、重试次数与仲裁。先验证权限和工作区隔离，再让光子事件反映真实派单。后续考虑增量推送。以上均为下一阶段工作。
