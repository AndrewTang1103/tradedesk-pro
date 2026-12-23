# 外贸工作台 Pro · 更新日志（CHANGELOG）

本项目遵循 [语义化版本 SemVer 2.0.0](https://semver.org/lang/zh-CN/)：`MAJOR.MINOR.PATCH`。

## [7.2.6] - 2026-12-22

### 新增与体验优化
- **3D 地球高清渲染与智能防堆叠 (`web/earth.js`)**：
  - 启用 `useBrowserRecommendedResolution: false`、`resolutionScale`（最高 2x HiDPI）、`FXAA` 抗锯齿与更低 `maximumScreenSpaceError = 1.35`，默认底图升级为高清卫星图 + 边界地名注记，联网受限自动回退至高德 2x 高清中文地图 / 离线地形并记住用户选择。
  - 起运港标签固定在圆点下方、客户标签固定在右侧并按港口聚合、在途船按 `0.45°` 坐标桶聚合（过滤手机号/邮箱等噪音船名），彻底解决多票货物与起运港文字叠压问题；点击聚合气泡可在右侧一键逐票核对、重新识别或删除。
- **客户重复合并（多联系人无损保留）与显性删除渠道 (`entity.py`, `cust_clean.py`, `app.py`, `web/crm_cards.js`, `web/app.js`)**：
  - `entity.merge_customers()` 扩充至全部 18 张业务表（含 `quotations`、`deals`、`customer_visits`、`ship_tracks`、`ship_uploads`、`pay_contracts`、`samples`、`file_index` 等），合并时将双方主/次联系人自动沉淀至 `customer_contacts` 并保留备注，返回 `log_id` 支持一键无损撤销。
  - 客户 360 卡片视图与详情抽屉顶部新增「合并 / 删除」直达按钮；多联系人卡片前置展示于抽屉「1. 概览」；合并预览准确提示「双方联系人均保留至多联系人列表」。
- **Windows 关闭窗口常驻系统托盘与退出二次确认 (`launcher.py`, `InquiryCRM.spec`)**：
  - `_tray_image()` 规范化为 64×64 RGBA 图标并提供品牌蓝兜底图，`make_tray()` 等待 `setup` 就绪并记录异常；`InquiryCRM.spec` 显式补齐 `pystray._win32` 等隐藏导入。
  - `_on_closing()` 改为返回 `False` 后延迟 20ms 异步隐藏窗口避免 WinForms 竞态，首次最小化弹气泡提示；托盘恢复窗口追加 Win32 置顶唤起；点击托盘「退出外贸工作台 Pro」弹出原生置顶确认框，未点「是」绝不停止后台服务。

## [7.2.5] - 2026-12-22

### 修复与识别增强
- **彻底消除后台跳 CMD / PowerShell 黑框闪烁**：
  - 在 `core.py` 新增公共 `win_no_window_kwargs()`（`CREATE_NO_WINDOW` + `STARTUPINFO(SW_HIDE)`），统一接入 `payment_ai.py`（Windows OCR PowerShell）、`notifier.py`、`parser.py`、`tracking.py`、`commercial.py`、`updater.py` 与 `voice_asr.py`。
  - `payment_ai._read_image()` 新增 `fast=True` 模式供提单 OCR 原图直出，避免套用收款回单多变体试错循环反复调起 PowerShell，识别速度提升 4 倍。
- **全面修复扫描件与双语提单漏认/误认**：
  - `tracking.read_file_text()` 扫描件 PDF 优先使用 `pypdfium2` 渲染，彻底修复附页倒置导致整页丢失提单号与柜号的问题（临时图放系统临时目录并自动清理）。
  - 过滤 `MOBILE / EMAIL / TEL / 地址` 等联系方式误认作船名，拦截 8 位以上纯数字误认作航次（修复 `MOBILE: + 966530170024` 截胡 `Ocean Vessel`）。
  - 支持 `ßL` OCR 误读、中文标签（`提单号`、`船名`、`航次`、`装货港`、`卸货港`、`2026年09月28日`）、7~10 位字母前缀提单号（如 `TSLTIWA610W5222`），并在 `_bl_from_name()` 中剥离上传自动添加的 14 位时间戳前缀。

## [7.2.4] - 2026-12-22

### 新增与更新通道升级
- **无源码公开 GitHub Releases 分发架构**：
  - 私有代码仓库 `tradedesk-pro` 保持源码保密；新增独立无源码公开分发仓库方案 `AndrewTang1103/tradedesk-pro-releases`（仅含 `README.md` 与 Releases 安装包）。
  - 新增 `tools/publish_release.py`（支持 `--create-repo` 一键建库、纯 ASCII 资产规范化、绝对 URL `release-manifest.json` 生成、私有仓库误配拦截与公网回验）。
  - 升级 `.github/workflows/release.yml` 支持在配置 `RELEASE_PUSH_TOKEN` 后打 Tag 自动发布 Windows + MacBook M 系列安装包至公开仓库。
- **Windows `--onedir` 全量热替换与开箱自动提醒**：
  - `core.py` 与 `tools/build_releases.py` 默认预置官方公开 `release-manifest.json` 地址并启用 `auto_check: true`。
  - `updater.py` 适配 Windows `--onedir` 全量暂存与 `ping` + `robocopy /MIR` 热替换 `_internal/` 和主程序，严格跳过 `data/`、`config.json`、`secrets.bin`；修复相对 URL 拼接并按平台自动选择完整包（Windows 优先 `windows`，macOS/源码优先 `patch`）。
  - `web/ui_shell.js` 启动 2.5 秒后静默检查一次更新并在左下角高亮提示 `新版可用`；`web/commercial.js` 新增自动检查开关与「恢复官方更新源」按钮。

## [7.2.3] - 2026-12-22

### 修复与算法升级
- **彻底修复 20GP / 40GP / 40HQ 装箱柜数相同及 3D 半箱空置问题**：
  - `packing.py` 补齐纵向分段 `len_bays`、横向排数 `cols`（如 `1200mm` 宽板自动降为 1 排防穿模）与实际柜型限高（`40HQ` `2400mm` / `20GP·40GP` `2095mm` / `40OT` `2180mm`），50mm×5m×1m 岩棉板 5,000㎡（常规 `14.5 kg/㎡`）下正确输出 `20GP = 13柜(410㎡/柜)`、`40GP = 7柜(820㎡/柜)`、`40HQ = 6柜(960㎡/柜)`。
  - 修复限重瓶颈与 `single_fixed_2200` 单板体积上限未随柜型容积（`33.2 / 67.7 / 76.3 m³`）缩放的问题；显式拦截超长/超宽板材（如 10m 板切 20GP），并为 6.0m 板装 40HQ 提供微调至 `≤ 5.90m` 翻倍装量的省柜建议。
  - 重写 `_build_3d_layout()` 为多段多排物理防穿模堆垛算法，5m 板在 40HQ 满柜中真实铺满前后 2 段 × 左右 2 排共 4 包，重心保持均衡。
- **同步前端装箱与报价单估算**：
  - `web/packing.js` 切换柜型自动联动 `max_weight_kg` 与 `pallet_fee_cny`、新增柜型内净规格条、渲染超长/省柜告警与一键切换按钮、动态显示 2D/3D 实际限高线，并为夹芯板增加单重偏离厚度一键校准提示。
  - `web/quote_template.js` 与 `quote_xlsx.py` 同步补齐 `len_bays`、`cols` 与 26.5t 限重封顶，侧视图支持绘制多段包件。

## [7.2.2] - 2026-12-22

### 修复与体验优化
- **彻底解决桌面快捷方式仍显示旧白框图标的问题**：Windows 资源管理器按文件路径缓存 `.ico` 缩略图，覆盖同名 `logo.ico` 仍会命中旧缓存。现新增独立文件名 `tradedesk_app.ico`，并在 `一键安装到本机.bat`、`commercial.py`、`TradeDeskCRM.iss` 与 `InquiryCRM.spec` 中统一指向 `tradedesk_app.ico` + 调用 Win32 `SHChangeNotify(0x08000000)` 与 `ie4uinit.exe -show` 强制刷新桌面。
- **强化原生桌面客户端质感**：
  - 在 Windows 上设置独立 `SetCurrentProcessExplicitAppUserModelID("Duowei.TradeDeskPro.CRM")`，使任务栏与窗口图标独立归属「外贸工作台 Pro」。
  - 原生窗口加载后自动注入 `td-desktop-app` 状态：隐藏非编辑区 Edge 右键菜单（输入框与选中文字仍保留复制/粘贴菜单）、屏蔽 `F12` / `Ctrl+U` / `Ctrl+Shift+I` 浏览器开发者快捷键、禁止菜单外壳误选文字与图片拖拽虚影。

## [7.2.1] - 2026-12-22

### 修复与性能优化
- **彻底修复启动闪屏卡顿/超时**：原启动闪屏内嵌在 `about:blank`/`null` 源，导致 JS `fetch('http://127.0.0.1:8765/api/health')` 触发跨域 CORS 拦截。现改为静态品牌闪屏 + Python `webview.start(func=...)` 零跨域轮询 `/api/health` 并直接调用 `win.load_url(URL)`；同时为本机 `/api/health` 补齐 `Access-Control-Allow-Origin: *`。
- **Windows 切换免解压高速 `--onedir` 架构**：移除 `--onefile` 与 UPX 压缩，每次双击不再往 `%TEMP%` 反复解压 92MB 资源与 DLL，实现秒开体验。
- **异步后置启动整理任务**：将 `entity.backfill_activities`、`entity.infer_stages`、`v3_entity_baseline` 与 `receivable.make_dunning_todos` 移至端口绑定后的后台守护线程，不再阻塞首次访问。
- **`Handler._send()` 兼容 `ConnectionAbortedError`**：避免本地健康探测断开时向日志打印噪音堆栈。

## [7.2.0] - 2026-12-22

### 新增
- **真正原生桌面客户端（WebView2 / WKWebView）**：
  - 引入 `pywebview`，Windows 默认使用系统原生 Edge WebView2、macOS 使用原生 WKWebView，无浏览器地址栏/标签栏、无中间「本地服务控制台」窗口。
  - 启动呈现深海蓝品牌启动闪屏（内嵌透明图标与加载动效），自动探测本机 `/api/health` 就绪后无缝进入安全登录页。
  - 支持关闭窗口缩至系统托盘继续后台收信提醒、二次双击自动唤醒已运行主窗口，并持久化 WebView 会话存储。
  - 保留 `--console` 启动参数供开发调试使用。
- **快速报价单（自动报价）集成出口退税与双口径毛利核算**：
  - 支持 **外贸企业免退税**（进项不含税成本 × 退税率）与 **生产企业免抵退**（FOB 货值 × 退税率）两种核算口径。
  - 支持按板型智能匹配（夹芯板/幕墙/钢筋桁架默认 `13%`，彩涂/压型单板默认 `0%` 不退税），支持全部 `13% / 9% / 0%` 切换以及单行点击退税标签循环调整。
  - 支持勾选 **「退税让利计入报价」**，自动按闭式公式重算对外外币单价（降价抢单同时守住含退税毛利红线）。
  - 底部汇总卡片升级为 5 项 KPI（板材总面积、不含退税毛利、预计出口退税、含退税财务毛利、对外总报价）；人民币内销报价（CNY）自动提示并关闭退税。
  - 新增 `POST /api/quote/calc_tax`，并将退税参数与测算汇总持久化在报价单 `install_meta_json` 中。
  - Excel 导出（`quote_xlsx.py`）仅在 **Sheet 4 内部成本与毛利核算表** 中增加退税率、预计退税、不退税增值税及附加、不含退税/含退税双口径毛利动态公式与汇总行，**Sheet 1 客户报价单保持零内部信息泄露**。

### 修复
- 新增仅限本机访问的免登录健康检查 `GET /api/health` 与带自定义请求头校验的 `POST /api/window/show`，修复开启 `require_local_login: true` 后旧启动器检测 `/api/settings` 401 而卡在「正在启动本地服务…」的问题。

## [7.1.0] - 2026-12-22

### 新增
- **单一来源版本管理**：新增根目录 `VERSION.json` 作为版本号、发布渠道、构建日期与更新说明的唯一真相来源；`core.py`、`InquiryCRM.spec`、`build_mac.sh`、`tools/build_releases.py` 全部动态读取。
- **数据库迁移台账**：`core.py` 的 `init_db()` 自动创建 `schema_migrations` 表，并记录每次版本升级时间与说明，确保后续版本升级可追溯、无损兼容。
- **内置更新引擎 (`updater.py`)**：
  - 支持通过远程 `release-manifest.json` 在线检查新版本、校验 SHA-256 并一键下载应用。
  - 支持管理员上传离线 `.zip` 更新包（轻量 `UpdatePatch.zip` 热更新包或完整包）执行无损升级。
  - 升级前自动备份 `data/inquiries.db` 至 `data/backups/pre_update_<old>_to_<new>_<ts>.db`，严格跳过 `data/`、`config.json`、`secrets.bin` 等用户数据与防路径穿越（Zip Slip）。
  - 在 `data/update_history.json` 持久化记录每次升级日志。
- **更新中心界面**：
  - 在「商业部署与授权」新增第 5 个标签页 **「版本与在线更新」**，支持查看当前版本、更新说明、在线检查与更新地址配置、离线包上传、升级历史记录。
  - 侧栏左下角显示可点击的版本链接（如 `v7.1.0 · 检查更新`），一键直达更新中心。
- **标准发布文档与 CI/CD**：
  - 新增 `DEVELOPMENT.md` 开发与发版规范文档。
  - 新增 `.github/workflows/release.yml` 自动验证、Windows x64 打包、原生 macOS Apple Silicon `.dmg` 打包与 Release 清单发布流程。
  - `tools/build_releases.py` 新增 `--bump patch|minor|major` 参数，并自动产出 `UpdatePatch.zip` 与含 SHA-256 的 `release-manifest.json`。

### 改进
- **标准首次启动与日常登录体验**：
  - 统一 Windows 与 macOS 默认商业配置 `require_local_login: true`，打开即进入标准企业安全登录页（首次初始化管理员 / 日常账号密码登录）。
  - 登录后直接进入「今日工作台」主页，不再被旧版全屏门面页 (`cover('A')`/`cover('B')`) 劫持。
  - 首次初始化管理员进入主页（或带 `?welcome=1` / 未关闭新手引导）后，自动弹出 7 章节交互式新手引导（`web/guide.js`），底部提供「关闭后不再自动弹出」勾选框，随时可通过顶栏 `? 新手引导` 重开。
- **登录页版本展示**：登录门户胶囊自动展示当前 `VERSION.json` 版本号。
- **macOS 发行包安全性**：macOS 安装包内附带干净的商业 `default_config.json`，首次安装时写入 `${SUPPORT_DIR}/config.json`（不覆盖已有用户配置）。

## [7.0.0] - 2026-12-21

### 里程碑功能
- 完成 7 章节完整交互式新手引导与 7 大主流邮箱 IMAP/SMTP 一键预设。
- 上线实时多源汇率服务（30 分钟缓存与离线回退）、涂层/镀层分档加价表、可编辑毛利率、40HQ 单箱海运费与钢托盘固定预填、Excel/PDF 1:1 同版式导出。
- 修复 `ResizeObserver` 虚假报错横幅与下拉框文字溢出/双箭头问题。
- 强化 macOS Sequoia 15+ 安装脚本兼容与引导提示，完成双平台发行包构建。
