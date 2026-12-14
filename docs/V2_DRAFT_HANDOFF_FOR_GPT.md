# TriBody v2「夜观 · Night Observatory」前端草稿分支交接文档（供 GPT / Codex 接手）

> **当前分支**：`draft/v2-night-observatory`（基于清洁的 v1 提交 `0d54b4f` 创建；未合并入 `main` 或 `feat/cosmic-three-body-frontend`）  
> **设计蓝图全文**：见同目录 [`docs/V2_NIGHT_OBSERVATORY_BLUEPRINT.md`](./V2_NIGHT_OBSERVATORY_BLUEPRINT.md)  
> **交接背景**：本轮 v2 重设计由 **Claude Opus 5.5 High**（创意与视觉总监）与 **Gemini 4 Neon**（前端、物理与渲染工程负责人）协作推进。Opus 在完成完整视觉蓝图及 HTML/SVG/i18n 后触发了 5 小时第三方额度上限，Gemini 已完成全部 owned JS/物理/渲染文件并冻结于当前草稿分支，等待 **GPT / Codex** 接手完成剩余样式重写（`web/styles.css`、`web/widget.html`）、全量自动化与实机视觉验收。

---

## 1. 当前进度总览

### 1.1 已完成 — Claude Opus 5.5 High（设计蓝图 + 语义骨架 + 徽标 + 双语词典）
- **`docs/V2_NIGHT_OBSERVATORY_BLUEPRINT.md`**：完整的 v1 诊断与 v2「夜观 · Night Observatory」视觉规范（“**Color is mass** — 仅三颗恒星携带色相，其余全部 chrome 均为纯墨色”）。
- **`web/favicon.svg`**：全新极简细线 Chenciner-Montgomery 8 字形双纽线（lemniscate）承载三颗不同大小、对应三体光谱色的星点。
- **`web/i18n.js`**：已补充并更新 v2 词条（含 `orbitExpand`、`orbitDemoTag`、`orbitWell` → `等势线` / `Contours` 等），完整保留 `verify_browser.py` 依赖的 `.wordmark` 与 `#cmdBtn`（`Ctrl+K`/`⌘K`）双语契约。
- **`web/index.html`**：重写为 56px 单层顶部栏（含居中 `nav.tabs`、合并 `signal-group`、图标化 `icon-cluster`、去掉营销 H1/kicker/nav-strip）+ 全出血天空 `#orbitMount.sky` + `.notebook`（`.horizon-line` + `#quotaGrid` + `.cockpit-grid` 中 `.panel-decisions` 优先置顶）。接入 `Geist` + `Geist Mono` + `Instrument Serif` + `Noto Serif SC`（`&text=%E4%B8%89%E4%BD%93` 轻量字集）。
- **`web/orbit.html`**：清除全部内联样式，改为 100vh 全出血独立星盘 `.orbit-standalone-shell` + 透明右侧遥测栏 `.orbit-side-hud`，并已接入 `scene.highlightStar(...)` 悬停联动。
- **已锁定的 5 项渲染/交互精调共识**：
  1. **速度耀斑上限**：尾迹速度加亮严控上限（`alpha ≤ 0.55`、`width ≤ 2.4px`），恒星核心在 `zoom=1` 时保持 `4–9px`，呈现“运笔提速”而非刺眼镜斑。
  2. **质心 `⊕` 与引力张力丝**：质心 `⊕` 固定 7px 十字臂、1px 线宽、~18% 墨色、零发光、不动画；成对引力张力丝为中性暖白（`rgba(232,228,220,α)`）、`0.75px`、最大透明度 `0.28`。
  3. **天空恒为夜空（Always-Night Aperture）**：Canvas 在 `data-theme="light"` 下依然绘制 `#04060A → #0A0F1A` 深空；亮色主题由 CSS 将 `.sky` 呈现为嵌入纸面笔记本的圆角天窗（`18px` 圆角 + 留白边距）；暗色主题由 CSS 在 `.orbit-stage::after` 上施加 `120px` 底部地平线渐隐（`pointer-events: none`）。
  4. **叠层 DOM 精简**：非独立页渲染 `.orbit-expand`（⤢ 跳转 `/orbit`）；`.orbit-era-pill` 去边框作纯文本读数，`.orbit-sync` 紧随其后作微弱等宽时间戳；移除 `.orbit-route-labels` 与 `.orbit-events`。
  5. **星盘工具图标化**：所有 `.orbit-tools button[data-action]` 均含 `data-icon`、`aria-label`、`title`、内部 `<span>` 文本（以及 `well`/`pause` 上的 `aria-pressed`），CSS 通过 `::before` 渲染符号（`well: ◌`、`perturb: ✦`、`reset: ⟲`、`in: +`、`out: −`、`pause: ❙❙` / `▶`）。

### 1.2 已完成 — Gemini 4 Neon（3D 物理引擎 + Canvas 2D 渲染器 + 控制器 + 策略工作台）
全部 6 个前端 JS 文件已通过 `node --check` 语法校验，且全套 `python3 -m unittest discover -s tests`（含 GPU 护栏单测）当前为 **57/57 通过**：
- **`web/physics.js`**：
  - 自适应子步 RK4 3D 引力积分器（近星点自动提至 6 子步），`CORE_EXCLUSION = 0.18`、`SOFTENING_SQ = 0.045` 释放真实弹弓效应；
  - **近距时间膨胀（Time Dilation）**：当最小星距 `< 0.88` 时平滑减速至 `0.34×` 并于约 1s 内缓释回 `1.0×`；`prefers-reduced-motion` 下稳态 `0.25×` 运行；
  - **真实 Chenciner-Montgomery 8 字共振（`stable`）**：真实牛顿引力积分 + 极轻长期漂移锁相，过渡无跳变；
  - **零 GC 环形缓冲尾迹**：每体预分配 720 点 `Float32Array` + 弧长/时间自适应采样，初始预热 `6.6s`（首帧即呈现完整长尾迹书法）；
  - 暴露 `getPairTensions()`（`1/r²` 归一化张力）与 `getBarycenter()`。
- **`web/orbit.js`**：
  - 恒夜深空渐变（`#04060A → #0A0F1A`）+ 单条极淡离屏斜向星尘带 + 暗角 + 3 层低对比视差星场；
  - 4–9px 近白星核（`#EEF3FF` / `#ECFFF8` / `#FFF4E8`）+ 3× 内晕 + 14× 缓存外晕（色相仅存在于外晕与尾迹：`#7EA4FF` / `#5ED6B2` / `#FFA45E`）；活跃星体 0.6Hz 呼吸日冕 + 柔和脉动波纹（满足单星无连线脉冲 E2E）；
  - 10 频段批量多段线尾迹（`lineJoin='round'`, `lineCap='butt'`，彻底消除 v1 断珠）+ 限幅加速耀斑层（`alpha ≤ 0.52`, `width ≤ 2.35px`）；
  - 7px 静默质心 `⊕` + 中性暖白 `1/r²` 张力丝 + 默认关闭的点阵洛希等势线（Marching Squares 虚线等势面，点击 `well` 开启）；
  - 单光子定向交接（源星色弧线飞行 ~1.3s + 目标星体到达涟漪，无画布文字胶囊）；
  - 无轨道椭圆的 1.5px 微型会话卫星 + 12 点细丝尾迹；
  - **Canvas 直绘 18px 45° 细线引出线 + 锚点**，配合透明 `.orbit-nodes button[data-side="left|right"][data-dim="true|false"]`；
  - 极慢自动漂移（~6 分钟/圈，交互后 8 秒恢复）、平滑指数缩放、暴露 `highlightStar(id|null)` 与 `focusStar(id)`。
- **`web/cockpit.js`**：更新至 v2 星体光谱色；`#quotaGrid` 悬停实时联动 `orbitScene.highlightStar()`、点击 `focusStar()`；`normal` 压力省略 `.pressure-tag` 并在 `.quota-card` 写入 `data-pressure`；待拍板为空时向父级 `.panel-decisions` 写入 `data-empty="true"`；任务行移除 `.task-pipeline` 仅保留 `.task-charge-strip` 1px 细线；滚动时写入 `document.body.dataset.scrolled="1|0"`；支持 `data-i18n-title`。
- **`web/strategy.js`**：4 套预设卡片内嵌 SVG 三点权重图徽（`.preset-glyph`）；去掉全大写等宽徽标；滑块容器写入 `data-role="hub|executor|advisor"`、`--slider-accent` 与实时 `--pct` 进度变量；策略契约 JSON 折叠进 `<details class="contract-disclosure">`。
- **`web/widget.js`**：同步更新 v2 星体光谱色与语义化类名（移除内联样式）。
- **`web/api-client.js`**：已验证完全兼容现有接口与 Codex 未来 `/api/strategy` 协议，无需改动。

---

## 2. 待 GPT / Codex 接手完成的精确工作清单

### 任务 1：完整重写 `web/styles.css` 与 `web/widget.html`
请严格对照 [`docs/V2_NIGHT_OBSERVATORY_BLUEPRINT.md`](./V2_NIGHT_OBSERVATORY_BLUEPRINT.md) 重写 `web/styles.css`（当前文件仍为 v1 样式）并同步精简 `web/widget.html`，完整覆盖以下已落地的 HTML/JS 钩子：

#### A. 色彩与排版令牌
- **暗色默认**（`:root, html[data-theme="dark"]`）：`--bg: #05070B`、中性墨色文字层级（无蓝底/无紫调）、`--body-hub: #7EA4FF`、`--body-executor: #5ED6B2`、`--body-advisor: #FFA45E`、`--signal: #FF6B5E`。
- **亮色主题**（`html[data-theme="light"]`）：纸面底 `--bg: #F2EEE6`、墨色 `--ink-1: #14171C`；**`.sky` 保持深空暗色天窗**（`border-radius: 18px` + 左右顶部留白边距，`overflow: hidden`）。
- **字体栈**：`Geist`（UI 正文）、`Geist Mono`（`font-variant-numeric: tabular-nums`）、`Instrument Serif`（仅用于 `.wordmark-latin`、大号额度数字 `.ring-center`、弹窗标题、空态提示）、`Noto Serif SC`（`.wordmark-glyph`「三体」）。禁止在普通标签上使用全大写宽字距 mono。

#### B. 顶栏与导航（`web/index.html` & `web/orbit.html`）
- `.topbar`：56px 单层吸顶透明栏；当 `body[data-scrolled="1"] .topbar` 时显现极细底部发丝线与轻磨砂；`.topbar-sky` 用于 `/orbit`。
- `.brand-group` > `.brand-icon` + `.wordmark`（`.wordmark-glyph` + `.wordmark-latin` + `small`）。
- `.signal-group`：将 `#statusPill[data-mode="live|demo|offline"]` 与 `#demoToggle` 视觉组合为统一「实盘 / 演示」分段控件；`#readOnlyPill`。
- `nav.tabs`：顶栏居中极简纯文本分段标签（`button[data-tab][aria-pressed="true"]`）；移动端 `≤760px` 折至安全横向滚动行。
- `.top-actions`：`#menuBarBtn` + `#menuBarPopover`、`.kbd-btn`（`#cmdBtn`）、`.icon-cluster` > `.icon-btn`（`#lanBtn`、`#refreshBtn`、`#themeBtn`，内含 `<svg>` 与 `.sr-label` 视觉隐藏文本，桌面 1440px 保持可点击）、`.lang-switch`、`#newTaskBtn.primary`。

#### C. 3D 夜观天空与叠层（`web/orbit.js`）
- `#orbitMount.sky`：全出血 `height: clamp(520px, 64vh, 780px)`，无外框；暗色模式下 `.orbit-stage::after`（`pointer-events: none`）施加底部 ~120px 向 `--bg` 的平滑地平线渐隐。
- `.orbit-header`：叠置于天空左上（24px 安全内边距），包含纯文本无框 `.orbit-era-pill`（`.era-dot` + `.orbit-era-text` + `.orbit-era-metric`）与紧邻的 `.orbit-sync` 微弱等宽时间戳。
- `.orbit-demo-badge`（天空右上，琥珀发丝线 `DEMO · synthetic` / `DEMO · 合成遥测`）与 `.orbit-expand`（⤢ 跳转 `/orbit` 按钮，仅 Cockpit 存在）。
- `.orbit-nodes button`：**无边框、无背景盒、透明浮标**（**严禁 `backdrop-filter`**，见第 3 节护栏！）；支持 `data-side="left|right"`（左右文字对齐配合 Canvas 45° 引出线）和 `data-dim="true|false"`（非焦点星体降至 ~35% 透明度）；内含 `<strong><i class="star-dot"></i>...<em class="star-pct"></em></strong><small>...</small>`（**严禁对 `<small>` 使用 `display:none` 或 `visibility:hidden`**，可用 `opacity` / 紧凑排版在悬停时增强对比）。
- `.orbit-toolbar`（天空底部 24px 安全内边距）：左侧 `.orbit-regime-group` 分段切换；中间 `.orbit-hint`（`[data-dismissed="1"]` 渐隐）；右侧 `.orbit-tools` 图标按钮（`button[data-action]` 使用 `::before` 渲染符号：`well` `◌`、`perturb` `✦`、`reset` `⟲`、`in` `+`、`out` `−`、`pause` `❙❙` 且 `[aria-pressed="true"]::before` 切为 `▶`，内部 `<span>` 视觉隐藏保留无障碍文本）。
- `.orbit-card`：点击星体时浮现的克制检视抽屉/卡片（`.orbit-close`、`.orbit-card-heading`、`<dl>`、`.orbit-sats`、`.orbit-actions`）。

#### D. 地平线遥测条与观察笔记区（`web/cockpit.js`）
- `.notebook`：地平线下方居中内容流；`.horizon-line` 承载极简单行 `#routingBanner`（`#routingTier` + `#routingText`）与 `#agySync`。
- `#quotaGrid.quota-grid`：三列以极细垂直发丝线分隔（非卡片盒子）；每列 `.quota-card[data-focus-star][data-pressure]` 含 `.quota-head`（`.quota-name` + 仅预警/紧张时出现的 `.pressure-tag`）、`.quota-ring-layout`（2px 细圆环 `.ring-box` + Instrument Serif 大字号 `.ring-center` + 等宽 `.quota-stats`）、`.quota-foot`。
- `.cockpit-grid`（8/4 非盒子分栏）：
  - `.panel-decisions`：有待拍板项时作为琥珀左竖线高亮提示条（`.decision-card` + `.decision-options`）；**当 `.panel-decisions[data-empty="true"]` 时自动折叠隐藏**。
  - `.panel-tasks`：无嵌套盒子的行式任务列表 `.task-row`，底部或顶部用 1px `.task-charge-strip`（`var(--task-color)`）表达进度，悬停轻抬升；`.filter-row`、`.chip-group`、`.search-input`、`.task-top`、`.task-meta`、`.task-notes`、`.task-actions`。
  - `.cockpit-side`：无框堆叠的派单光流 `#dispatchesFeed` 与顾问关口账本 `#gatesFeed`（`.feed-list`）。

#### E. 协同策略工作台（`web/strategy.js`）
- `.strategy-section`（去重边框，用留白与细分割线分区）、`.strategy-actions`。
- `.preset-grid` + `.preset-card[aria-pressed="true"]` + `.preset-head` + `.preset-glyph`（SVG 三点权重图）。
- `.matrix-table` + `select[data-role="hub|executor|advisor"]`。
- `.review-flow-list` + `.review-rule-row` + `.review-chain`。
- `.threshold-list` + `.threshold-item[data-role="hub|executor|advisor"]`：自定义 `<input type="range">` 轨道与滑块，利用 `--slider-accent` 与实时 `--pct` 渲染对应星体色（彻底消除默认浏览器蓝色滑块！）。
- `details.contract-disclosure` > `summary` + `textarea.contract-preview`。

#### F. 独立 `/orbit` 与 `/widget` 视图
- `body.orbit-standalone` / `.orbit-standalone-shell`：**严格 `height: 100dvh; overflow: hidden`**，桌面 1440×900 零纵向滚动；`#orbitFull.sky-full` 占满视口；`.orbit-side-hud` 为轻量透明右侧浮轨（`.side-routing` + `.side-quotas` > `.quota-card.readout` + `.ring-box.ring-sm` + `.readout-body` + `.readout-stats`）；移动端 `≤760px` 折到底部紧凑区域且保证 `#orbitFull canvas` 清晰可见。
- `web/widget.html`：同步字体栈与 Night Observatory 极简墨色样式，保留 `#widgetStatus`、`#widgetUpdated`、`#widgetRings`（`.popover-ring-item` ×3）、`#widgetDecision`、`#widgetTasks`、`#widgetRoute`、`#widgetRefresh`。
- 弹窗与辅助组件：`<dialog>`（`.field-row`、`.cmd-dialog`、`.cmd-results`、`.shortcut-list`、`.detail-notes`、`.detail-subhead`、`.lan-note`、`.lan-url-row`、`.code-snippet`、`.popover-decision-q`）、`#toast`、用量页 `.charts-grid` / `.donut-wrap` / `.bars-wrap`、设置页 `.prompt-box` / `.roles-form-grid` / `.role-edit-card`。

### 任务 2：全量自动化验证
完成 `web/styles.css` 与 `web/widget.html` 后，必须运行并确保 4 项验证全部通过：
```bash
python3 -m unittest discover -s tests
python3 scripts/verify_setup.py
python3 scripts/privacy_audit.py
python3 scripts/verify_browser.py
```

### 任务 3：实机视觉截图巡检与文档收尾
1. 启动临时 `TriBodyApp(demo_mode=True)` + Playwright 截取 2× DPI 实机图（暗色首页 `1440x960`、亮色天窗首页 `1440x960`、全屏 `/orbit` `1440x900` 及 3 帧连续运动序列、策略页 `1440x960`、移动端 `/orbit` `390x844`），逐帧检查：
   - 无标签/控件重叠、无水平溢出、`/orbit` 1440×900 零垂直滚动；
   - 暗色天空自然融入页面、亮色天窗对比克制高级、尾迹顺滑无断珠、星核通透不糊白、滑块随角色着色。
2. 根据巡检结果做至少一轮打磨，最后更新 `docs/FRONTEND_HANDOFF.md` 同步反映 v2 最终架构与验收记录。

---

## 3. 绝对不可破坏的自动化护栏清单

1. **GPU 与性能护栏（`tests/test_tribody.py::test_orbit_renderer_power_and_gpu_guardrails`）**：
   - `web/styles.css` 中必须包含字面选择器 **`.orbit-nodes button {`**，且其规则块（至第一个 `}`）内 **禁止出现 `backdrop-filter`**；
   - `web/orbit.js` 保持 Canvas 2D、`IntersectionObserver`、`targetFrameMs`、`measureNodeSizes`，禁止 `clip('evenodd')`；
   - `web/cockpit.js`、`web/orbit.html`、`web/widget.js` 保持 `visibilitychange` 与 `document.hidden`。
2. **Playwright 13 项 E2E 契约（`scripts/verify_browser.py`）**：
   - 必须保留 `[hidden] { display: none !important; }`；
   - `.orbit-nodes` 的 `inner_text()` 必须包含活动状态文本（如 `"运行中"`）——因此 **禁止** 对 `.orbit-nodes button small` 设置 `display: none` 或 `visibility: hidden`；
   - `.wordmark` 包含 `"三体"`（中文）与 `"Three-Body Agent Cockpit"`（英文）；
   - `#cmdBtn` 的 `inner_text()` 必须严格等于 `Ctrl+K` 或 `⌘K`（不可混入图标字符）；
   - 桌面 1440px 下 `#refreshBtn`、`#lanBtn`、`#demoToggle`、`#agyToggle`、`[data-set-lang="en"]`、`[data-tab="usage"]`、`#menuBarBtn` 必须保持可见且可点击；
   - 保留核心选择器：`#statusPill[data-mode]`、`#quotaGrid .quota-card`（×3，含 `.ring-center`）、`[data-edit-quota]`、`#agySync` / `#agyStatus`、`#popoverRings .popover-ring-item`、`#popoverTasks .popover-task-row`、`#donutWrap svg`、`#barsWrap svg`、`#sideQuotas .quota-card`（×3）、`#widgetRings .popover-ring-item`、`#orbitFull canvas`、`#orbitFull[data-active-pulses]`。
3. **隐私审计红线（`scripts/privacy_audit.py`）**：
   - 仓库内所有受追踪文件禁止出现个人本机路径、真实邮箱或真实密钥。
