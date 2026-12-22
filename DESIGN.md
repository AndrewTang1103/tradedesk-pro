# DESIGN.md · 外贸工作台 Pro（InquiryCRM v7.0）设计语言与审美审核规范

> 本规范参照 **google-labs-code/design.md** 标准组织，设计基线融合 **Twenty CRM**（4px 栅格、高密度商务工作台、卡片与右侧抽屉联动）、**Shopify Polaris**（卡片信息层级与空状态/异常提示规范）、**Vercel Web Interface Guidelines**（无障碍、键盘焦点与微交互工程准则）及本项目内置 `--sk-*` 轻拟物控件体系。  
> 所有新增页面、重构模块与交付验收均以此文件为**唯一视觉真源（Single Source of Truth）**，并由 [tools/review.py](tools/review.py) 自动校验。

---

## 1. Visual Theme & Atmosphere（视觉基调与氛围）

- **产品气质**：面向专业外贸 B2B 团队与企业级销售管理的「冷静、高信噪比、可长期盯盘」的桌面级商业工作台（Calm High-Density Workspace）。
- **结构原则**：
  - 采用 **4px / 8px** 空间栅格与大留白层次，面板（`.panel`）依靠 `var(--bg)` 与 `var(--panel)` 的表面色差及 `1px` `var(--line)` 细描边分层，不做卡片套卡片的视觉拥挤。
  - 复杂业务统一采用 **「列表/看板卡片（3 层核心信息） + 右侧宽抽屉（渐进披露）」** 架构：主卡片只展示识别名、核心量化指标（金额 / 逾期 / 赢率 / 下一步）、首要快捷动作；细节沉淀到 `.v7-drawer-wide` 右侧抽屉或折叠块（`.v7-mask-panel` / `.v7-c360-fold`）。
  - 禁止模板化营销装饰：不做背景渐变大色块、不做毛玻璃模糊、不做霓虹彩色阴影、不做无意义纯装饰图标卡片。

---

## 2. Color Palette & Semantic Roles（色彩令牌与深浅色规范）

所有颜色必须引用 [web/apple.css](web/apple.css) 定义的 CSS Custom Properties，严禁在业务视图或浅色规则里写死未受深色模式覆盖的背景色（如裸写 `#fff` 面板）。

### 2.1 浅色主题（Light Mode）

| 角色 | 令牌 | Hex 值 | 严格用途边界 |
|---|---|---|---|
| 页面底色 | `--bg` | `#f5f5f7` | 应用主画布、侧栏背景、吸顶顶栏底色 |
| 主卡片/面板 | `--panel` | `#ffffff` | 内容面板、商机/客户卡片、抽屉主体 |
| 次级表面 | `--panel-2` | `#f5f5f7` | 泳道列底、KPI 内嵌格、工具条、输入框悬停态 |
| 分隔与描边 | `--line` / `--line-2` | `#e8e8ed` / `#d2d2d7` | 1px 细分割线、表单边框、卡片轮廓 |
| 主文字 | `--ink` | `#1d1d1f` | 标题、正文、关键业务值（对比度 ≥ 7:1） |
| 次要说明 | `--muted` / `--faint` | `#6e6e73` | 字段标签、次要元数据、空状态提示（对比度 ≥ 4.5:1） |
| 品牌主色 | `--brand` | `#0071e3` | 主行动按钮、当前选中态、主要聚焦线、活跃数标 |
| 钱与逾期信号色 | `--accent` / `--accent-soft` | `#b3470d` / `#fdf0e8` | **仅限金额预警、即将到期、逾期提醒、角标数量** |
| 成功/赢单 | `--green` / `--green-soft` | `#1a7f4b` / `#e6f4ea` | 赢单成交、回款已到账、审批放行、健康状态 |
| 危险/拦截 | `--red` / `--red-soft` | `#c4271b` / `#fdecea` | 删除操作、红线拦截、超期告警 |

### 2.2 深色主题（Dark Mode · `html[data-theme="dark"]`）

| 角色 | 令牌 | Hex 值 |
|---|---|---|
| 页面底色 / 侧栏 | `--bg` / `--side` | `#000000` |
| 主面板 / 卡片 | `--panel` | `#1c1c1e`（扩展卡片 `#18181b`） |
| 次级表面 / 泳道列 | `--panel-2` | `#2c2c2e`（扩展次表面 `#222226`） |
| 主文字 / 次要文字 | `--ink` / `--muted` | `#f5f5f7` / `#a1a1a6` |
| 品牌主色 | `--brand` | `#2997ff`（高亮蓝，保证深底 4.5:1+ 对比度） |
| 语义信号色 | `--accent` / `--green` / `--red` | `#ff9f5a` / `#30d158` / `#ff6961` |

### 2.3 深浅色即时切换纪律

- 切换主题时，通过 `.v7-no-trans` 临时禁用全量 CSS transition 并执行同步回流（`void root.offsetWidth`），确保 Chromium 下卡片、泳道、日历引擎（`.ec-dark`）与文字颜色在 1 帧内完整重绘，不残留浅色白块或闪烁。
- 第三方日历等独立容器必须同步维护其暗色类名（如 `#wsCalEngine.ec-dark`）且不得用通用 `border-color` 覆盖局部 `border-left-color` 分类色条。

---

## 3. Typography & Numeric Discipline（字体体系与数字排版）

- **本地离线字体栈**（零外网 CDN 依赖，全量覆盖 GB2312）：
  - `var(--ui)` = `"TD Inter", "TD Sans SC", -apple-system, "SF Pro Text", "PingFang SC", "Microsoft YaHei UI", "Noto Sans SC", system-ui, sans-serif`
  - 字体文件打包于 `web/fonts/`（`Inter` 4 字重 + `NotoSansSC` 3 字重，OFL 授权）。严禁在 `web/workbench_v7.css` 中引用未定义的 `--font` 变量，统一使用 `var(--ui)`。
- **字号阶梯**：
  - 辅助说明 / 标签：`11.5px – 12.5px`
  - 表单 / 列表 / 正文：`13px – 14px`（`line-height: 1.5`）
  - 卡片主标题 / 模块标题：`16px – 20px`（`font-weight: 700`）
  - 顶部页面主标题：`32px`（`letter-spacing: -0.02em`）
- **数字对齐**：所有 KPI 指标、金额（USD/CNY/EUR）、百分比、日期与编号（`DL-` / `VST-` / `CON-`）必须启用 `font-variant-numeric: tabular-nums`。
- **中文习惯禁令**：禁止使用 `text-transform: uppercase`（中文界面无需强制全大写标签）。

---

## 4. Radii, Elevation & Depth（圆角、阴影与层级）

- **圆角令牌（`--rad-1..4`）**：禁止随意硬编码像素圆角，严格按容器尺度嵌套：
  - `--rad-1: 6px`：内部小徽章、快捷键标签、事件胶囊
  - `--rad-2: 10px`：输入框、小按钮、列表项、抽屉折叠条
  - `--rad-m: 16px`：业务卡片、悬停浮层菜单、紧凑 KPI 块
  - `--rad-3: 20px`：主内容面板（`.panel`）、英雄焦点卡、泳道列
  - `--rad-4: 24px`：全屏登录卡、大型引导浮层；药丸按钮/胶囊标签统一使用 `999px`
- **阴影规则**：
  - 静态面板与列表卡不加弥散投影，使用 `0 0 0 1px var(--line)` 分层。
  - 悬停抬升统一用 `var(--lift)`；弹窗/下拉菜单/右侧抽屉等浮层统一用 `var(--elev)`。
  - **零毛玻璃**（`backdrop-filter` / `filter: blur` 上限为 0）、**零装饰渐变**（除 `--sk-*` 轻拟物控件高光令牌外，渐变上限 ≤ 2）。
- **层级秩序**：禁止 `z-index >= 9999`，浮层保持在 `20–120` 的有序区间内。

---

## 5. Motion & Micro-Interactions（动效与微交互克制）

- **唯一缓动曲线**：统一使用 `var(--ease)`（`cubic-bezier(.2, .8, .2, 1)`），常规过渡 `--dur: 320ms`，按压回弹 `--dur-press: 90ms`。
- **性能与可维护性**：严禁 `transition: all`（必须精确声明 `transform` / `background-color` / `box-shadow` / `opacity`）。
- **悬停菜单体验**：下拉与阶段推进菜单必须包含透明桥接伪元素（`::before` / `::after` 覆盖菜单间隙）与 `150ms–160ms` 离开缓冲，保证鼠标斜向移入选项时不闪退。
- **可关闭动效**：全局通过 `html[data-motion="reduce"]` 彻底关闭所有动画、滚动进度条与悬停位移，支持设置页切换与系统级偏好同步。

---

## 6. Interaction, Accessibility & Copywriting（无障碍与文案规范）

参照 **Vercel Web Interface Guidelines** 与 **Shopify Polaris**：

- **键盘与焦点**：全站交互元素必须保留可见 `:focus-visible` 焦点环（禁止裸写 `outline: none` 而不给替代焦点态）；支持 `Ctrl + K` 全局搜索与 `Alt + D` 深浅色切换。
- **可识别语义**：
  - 所有纯图标按钮必须具备 `aria-label` 或 `title`；
  - 所有 `<img>` 必须具备 `alt`；
  - 全局通知 `#toast` 必须具备 `role="status"` 与 `aria-live="polite"`；
  - `<meta name="viewport">` 不得禁用用户缩放；桌面端可点击热区不少于 `24px × 24px`。
- **安全与可逆操作**：
  - 删除客户、商机、拜访、合同、文档等操作一律采用「软删除 + `undoToast` 即时撤销 + 回收站恢复」，不静默丢数据。
  - 空状态与报错文案遵循 **「加粗说明当前状态 + 一句明确原因 + 直达动作按钮」**，禁止只显示空表格或冷冰冰错误码。

---

## 7. Benchmark Library & Release Gate（开源对标库与发版审核机制）

| 维度 | 外部开源参考基准 | 本项目落地机制 |
|---|---|---|
| **架构与密度** | Twenty CRM (`twentyhq/twenty`) | 客户 360 宽抽屉 + 多商机独立管道（一客多单） |
| **工程与无障碍** | Vercel Web Interface Guidelines (`vercel-labs/web-interface-guidelines`) | [tools/review.py](tools/review.py) 自动扫描字体令牌、ARIA、焦点环与越界样式 |
| **组件与文案** | Shopify Polaris / GitHub Primer / Component Gallery | 统一空状态引导卡、中文直观动词（`+ 新建商机`、`转合同`） |
| **灵感与视觉对标** | Mobbin / Refero / `VoltAgent/awesome-design-md` | 每次新增模块前在 [docs/审核评分机制.md](docs/审核评分机制.md) 过双关 |

- **发布红线**：每次改动执行 `python tools/review.py`（全量加 `--live http://127.0.0.1:18767` 与 `--full`），**机器总分 ≥ 90 可直接交付；80–89 须列明扣分项说明；< 80 禁止交付**。
