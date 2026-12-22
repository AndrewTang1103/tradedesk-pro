# 外贸工作台 Pro · 更新日志（CHANGELOG）

本项目遵循 [语义化版本 SemVer 2.0.0](https://semver.org/lang/zh-CN/)：`MAJOR.MINOR.PATCH`。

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
