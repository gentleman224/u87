# TriBody 前端重设计架构与 Codex 后端开发交接文档

> **分支**：`feat/cosmic-three-body-frontend`  
> **适用对象**：后续负责后端架构、任务调度器、自定义分工策略与相互审核引擎开发的 **Codex**（及多 AI 协作团队）  
> **协作定位**：前端负责「三体引力天文台（Celestial Observatory）」视觉呈现、实时遥测可视化、策略配置工作台与低摩擦监工体验；后端（Codex 接手）负责持久化分工策略、动态任务调度、跨模型相互审核闭环与额度采集/护栏执行。

---

## 1. 设计理念与产品哲学

### 1.1 从「静态三球仪表盘」到「三体引力天文台」
旧版前端以传统暗色网格 SaaS 面板为主，三个 AI 被固定在近乎静止的平面坐标上，缺乏「三体」应有的引力牵引、混沌演进与空间纵深感。本次重设计将产品重塑为 **深空天文台 · 精密星仪（Celestial Observatory）**：

- **空间优先（Spatial-First Hero）**：3D 三体引力星盘成为首页视觉核心，而非退居次要模块。
- **真实三体物理即协作隐喻**：
  - **三颗恒星 = 三个智能体**：
    - `hub`（默认 Gemini，蓝白 O 型星 `#68A8FF`）：中枢统筹、任务拆解与确定性回执验收。
    - `executor`（默认 Codex，翠青脉冲星 `#3AD6B4`）：多文件工程实现、自动化测试与高频交付。
    - `advisor`（默认 Claude，橙金巨星 `#E89558`）：高杠杆审美把关、架构分叉决策与返工仲裁。
  - **引力耦合与轨道纪元**：当两个智能体之间存在活跃派单 / 请示 / 互审链路时，物理引擎会轻微增强两者间的引力耦合，并在星盘顶部实时计算并展示 **「乱纪元 · 混沌引力」**、**「恒纪元 · 共振轨道」** 或 **「三星连珠 · 审校阵列」** 状态及瞬时最小星距（AU）与混沌系数（λ）。
  - **遥测即天体状态**：
    - 剩余额度 → 恒星光度、日冕范围与视半径缩放；低额度时切换预警 / 紧张诊断光环。
    - 燃烧速率 → 光球自转速度与日冕脉动频率。
    - 活跃会话 → 环绕对应恒星倾斜轨道运行的开普勒探针卫星及彗尾。
    - 派单 / 回执 / 请示 → 动态连接移动双星的弯曲潮汐等离子体光桥（Roche-lobe stream）与定向能量粒子包。
- **克制且高级的视觉体系**：
  - 暗色默认「深空黑曜石（Deep Obsidian `#06080e`）」+ 亮色「天球星图手稿（Celestial Atlas `#f3efe6`）」。
  - 摒弃网格背景线、暗底紫字、霓虹边框等廉价模板感，统一使用极细星光发丝线（`1px`）、真实时空引力阱 3D 曲面网格与垂直重力垂线来建立空间纵深。

---

## 2. 前端模块化架构

项目保持 **零构建依赖（Zero-Build Static Architecture）**，由 `tribody/server.py` 直接静态托管 `web/` 目录，确保在 macOS / Linux / Windows 及 iPad 局域网环境下开箱即用。

### 2.1 文件清单与职责

| 文件 | 职责与模块接口 |
|---|---|
| `web/physics.js` | **纯 3D 三体引力物理引擎**（`window.TriBodyPhysics`）。4 阶龙格-库塔（RK4）引力积分器、Plummer 软化、软边界势阱、质心归中、能量恒温器；支持 `chaos`（乱纪元混沌）、`stable`（Chenciner-Montgomery 8 字共振）、`syzygy`（三星连珠审校）三种轨道体制；计算 3D 时空引力势 `potentialAt(x, z)` 与引力波涟漪 `waves[]`。 |
| `web/orbit.js` | **三体引力天文台 3D 渲染器**（`window.TriBodyOrbit`）。基于高性能 Canvas 2D（兼容无头 Chromium 与全部 GPU 护栏单测）：多层视差星场与星云缓存、实时弯曲 3D 时空引力阱与星体垂线、程序化对流粒化恒星光球、体积日冕与望远镜星芒、近距离引力透镜微光、透视渐隐 3D 轨道丝带、开普勒会话卫星、动态潮汐光桥、交互式轨道相机与 `Shift+Click` 引力扰动。 |
| `web/api-client.js` | **统一 API 适配层与 Codex 后端对接边界**（`window.TriBodyApi`）。封装全部现有 REST 接口，并预置面向未来后端的 `saveStrategy()` / `loadLocalStrategy()` 契约适配器（优先探测 `POST /api/strategy`，若返回 404 则平滑降级写入 `POST /api/config` + `localStorage`）。 |
| `web/strategy.js` | **协同策略与相互审核工作台**（`window.TriBodyStrategy`）。位于主界面「协同策略（Strategy）」标签页，提供 4 套分工预设、5 领域职责分工矩阵（主责恒星 + 互审把关）、相互审核协议视图、动态额度护栏滑块与实时 JSON 策略契约预览/复制。 |
| `web/cockpit.js` | **主监工台控制器**。串联 3D 星盘、三体额度星条（点击卡片联动聚焦对应恒星）、人工拍板队列、带 5 阶段流转条（需求→方案→执行→互审→完成）的任务队列、光流日志、稀缺顾问账本、用量 SVG 图表、菜单栏速览弹窗、`Ctrl+K`/`⌘K` 命令面板与键盘快捷键。 |
| `web/i18n.js` | **中英双语词典**（`window.TriBodyI18n`），默认简体中文，支持无刷新瞬切英文及 URL `?lang=` 参数。 |
| `web/styles.css` | **Celestial Observatory 设计系统**。完整暗/亮双主题 CSS 变量、响应式布局（1440px 桌面至 390px 移动端）、严格遵守 `[hidden]` 规则与无动画层 `backdrop-filter` GPU 护栏。 |
| `web/index.html` | 主监工台入口（`/`），空间优先布局，集成 4 个一级视图：`overview`、`strategy`、`usage`、`setup`。 |
| `web/orbit.html` | 独立全屏 3D 引力星盘视图（`/orbit`），适合副屏 / iPad 局域网纯监工。 |
| `web/widget.html` / `web/widget.js` | 紧凑悬浮小窗 HUD（`/widget`）。 |
| `web/favicon.svg` | 全新深空三体星轨矢量徽标。 |

### 2.2 必须保留的回归护栏（Codex 修改前端或后端时请勿破坏）
1. **Canvas 2D 与性能护栏**（`tests/test_tribody.py::test_orbit_renderer_power_and_gpu_guardrails`）：
   - `#orbitMount canvas` 与 `#orbitFull canvas` 保持 Canvas 2D 上下文；
   - `.orbit-nodes button` 禁止使用 `backdrop-filter`；
   - `web/orbit.js` 保留 `IntersectionObserver`、`targetFrameMs`、`measureNodeSizes` 且禁止 `clip('evenodd')`；
   - `cockpit.js` / `orbit.html` / `widget.js` 保留 `visibilitychange` 与 `document.hidden` 休眠降频。
2. **Playwright 端到端测试契约**（`scripts/verify_browser.py`）：
   - 保留核心选择器与状态属性：`#statusPill[data-mode]`、`#demoToggle`、`#agySync`、`#agyToggle`、`#agyStatus`、`#quotaGrid .quota-card`、`#orbitFull[data-active-pulses]`、`#menuBarBtn`、`#menuBarPopover`、`#cmdDialog`、`#lanDialog` 等。
3. **隐私审计红线**（`scripts/privacy_audit.py`）：
   - 仓库内任何受追踪文件不得出现个人本机路径、邮箱或真实密钥。

---

## 3. 后端接口需求与扩展契约（供 Codex 接手）

### 3.1 现有已对接接口（保持向后兼容）
前端当前完全兼容现有 `tribody/server.py` 的全部端点：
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
- **在 `orbit.links[]` 中新增 `kind: "review"` 支持**：前端光桥与物理耦合引擎可直接点亮「互审潮汐桥」。

#### C. 策略驱动的任务调度器（优先级 P1）
- **`POST /api/scheduler/route`** — 输入任务领域（`domain`）、预估体量与优先级（`priority`），结合当前 `strategy.division_matrix`、实时三体剩余额度与熔断阈值，返回推荐的 `primary`、`reviewer`、`track`、是否需预扣顾问关口及解释文案（`reason_zh` / `reason_en`）。
- **`POST /api/scheduler/dispatch`** — 依据路由结果创建任务、生成单轴任务单、触发对应执行器（如 Codex CLI / 异步 Worker），并自动写入 `sessions` 与 `dispatches` 遥测，让 3D 星盘上的卫星与潮汐桥实时亮起。

#### D. 额度采集与实时推送增强（优先级 P2）
- **统一额度采集器插件架构**：在现有 Antigravity `agy usage` 之外，为 Codex / Claude / 自定义脚本提供统一的周期性额度与燃烧速率估算接口（写入 `quotas` 并在 `orbit.nodes[]` 暴露 `burn_rate_pct_per_h`、`eta_minutes`、`resets_at`）。
- **可选 SSE 推送（`GET /api/stream`）**：当前前端通过 `2s–5s` 轮询获取状态。Codex 后续可新增 Server-Sent Events 推送增量事件（任务状态变更、新派单光流、审核结论），前端只需在 `web/api-client.js` 中接入即可零侵入升级。
- **可选星盘物理提示字段**：在 `orbit.nodes[]` 中可选透传 `load_score`（0–1）或 `review_pending_count`，前端物理引擎可进一步用来调节引力质量与日冕活跃度。

---

## 4. 已完成内容与验证记录

### 已完成交付
- [x] **3D 三体引力物理引擎**（`web/physics.js`）：RK4 引力积分、三轨道体制切换、实时时空引力势与引力波扰动、动态恒纪元/乱纪元演化指标。
- [x] **三体引力天文台 3D 渲染器**（`web/orbit.js`）：程序化对流光球、体积日冕与望远镜星芒、3D 弯曲时空引力阱与垂直重力垂线、视差星场与星云、透视轨道丝带、开普勒会话探针卫星、动态潮汐等离子体光桥、近距离引力透镜微光、星体点击检视与 `Shift+Click` 引力扰动。
- [x] **全新 Celestial Observatory 视觉体系**（`web/styles.css`、`web/favicon.svg`）：黑曜石深空暗色主题 + 天球星图亮色主题，全面移除网格背景和霓虹边框模板。
- [x] **协同策略与互审工作台**（`web/strategy.js`、`web/api-client.js`）：分工预设、职责矩阵、互审规则、额度护栏滑块、策略 JSON 契约预览及向后兼容持久化。
- [x] **全视图升级**：首页监工台（`/`，含 5 阶段任务流水线与星条联动聚焦）、全屏引力星盘（`/orbit`）、悬浮小窗（`/widget`）、中英双语与响应式适配。

### 自动化验证与实机渲染检查
在提交前已完成以下全量验证（全部通过）：
1. `python3 -m unittest discover -s tests` — 全部单元测试与 GPU 性能护栏检查通过。
2. `python3 scripts/verify_setup.py` — 服务端健康、Live/Demo 隔离、API 读写、投递箱、静态资源全绿。
3. `python3 scripts/privacy_audit.py` — 0 敏感路径/密钥泄露。
4. `python3 scripts/verify_browser.py` — Chromium Playwright 13/13 端到端交互检查全部通过（桌面 1440×960、移动端 390×844、单星无连线脉冲、Antigravity 开关、主题与双语切换、菜单栏速览、`Ctrl+K`/`⌘K`、用量图表、`/orbit` 与 `/widget`）。
5. 实机多视图高清截图目视审校（暗色首页、暗色全屏星盘与引力波扰动、亮色恒纪元 8 字共振星图、协同策略工作台、移动端 390×844 适配）。

---

## 5. 给 Codex 的推荐接手顺序

1. **Step 1（策略持久化）**：在 `tribody/store.py` 与 `tribody/server.py` 中新增 `GET/POST /api/strategy`，将策略持久化至 `data/strategy.json` 并与 `tribody/routing.py` 联动，随后验证前端 `web/strategy.js` 自动命中新接口（不再走 404 fallback）。
2. **Step 2（动态路由与分工调度器）**：升级 `tribody/routing.py` 与 `tribody/executor.py`，让路由决策真正读取 `division_matrix`、`thresholds` 与实时额度，输出可解释的调度建议并支持一键派单。
3. **Step 3（相互审核引擎）**：在 `tribody/store.py` / `tribody/verify.py` 中落地 `reviews` 实体与 `/api/reviews*` 端点，把 SHA-256 确定性回执、返工计数熔断与 `advisor` 关口仲裁打通，并在 `tribody/orbit.py` 中投影 `kind: "review"` 活跃光流。
4. **Step 4（实时流与多源额度采集）**：实现可选 SSE `/api/stream` 与 Codex / Claude / Gemini 统一额度采集器，并在 `tests/` 中补充对应单元测试。
5. **验收命令**：每次提交前运行：
   ```bash
   python3 -m unittest discover -s tests
   python3 scripts/verify_setup.py
   python3 scripts/privacy_audit.py
   python3 scripts/verify_browser.py
   ```
