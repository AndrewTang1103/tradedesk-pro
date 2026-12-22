# 外贸工作台 Pro · 开发、发布与持续更新规范

本文档定义本项目的标准软件生命周期（SDLC），确保后续每次功能迭代、Bug 修复和客户现场升级均可预测、可回滚、零数据丢失。

## 1. 目录与数据隔离原则

- **程序代码目录（可更新覆盖）**：`*.py`、`web/`、`assets/`、`VERSION.json`、`capabilities.json`、`reply_templates.json`。
- **用户数据目录（严禁更新覆盖）**：
  - Windows 安装版：`%LOCALAPPDATA%\TradeDeskCRM\data\`、`config.json`、`secrets.bin`
  - Windows 便携版：`外贸工作台.exe` 同级 `data\`、`config.json`、`secrets.bin`
  - macOS `.app` 版：`~/Library/Application Support/TradeDeskCRM/data/`、`config.json`、`secrets.bin`
- **数据库兼容策略**：所有表结构变更均需写在 `core.py` 的 `SCHEMA` / `EXTRA_COLUMNS` / `init_db()` 迁移逻辑中，确保只增不破坏，并由 `schema_migrations` 表记录已执行的版本。

## 2. 版本号管理（单一真相来源）

所有平台与脚本均从根目录 [`VERSION.json`](VERSION.json) 读取版本号：

```json
{
  "version": "7.1.0",
  "channel": "stable",
  "build_date": "2026-12-22",
  "min_compatible_db": "7.0.0",
  "notes": ["..."]
}
```

使用 SemVer 规则：
- `PATCH` (`7.1.0 → 7.1.1`)：Bug 修复、小样式/文案优化。
- `MINOR` (`7.1.0 → 7.2.0`)：向下兼容的新功能模块。
- `MAJOR` (`7.1.0 → 8.0.0`)：重大架构升级或破坏性变更。

## 3. 标准用户入口链路

1. **登录页 (`login.html`)**：新安装实例打开即进入「首次企业初始化」创建管理员账号；已有账号则进入标准账号密码登录页（Windows / macOS 均默认 `require_local_login: true`）。
2. **主页 (`今日工作台`)**：登录成功后直达今日工作台，不弹出遮挡视野的旧版全屏覆盖页。
3. **新手引导 (`web/guide.js`)**：首次完成初始化进入主页时自动弹出 7 章节交互式配置向导；用户可勾选「关闭后不再自动弹出」，后续可随时通过顶栏 `? 新手引导` 重开。

## 4. 本地开发与验证命令

```powershell
# 1) Python 与 JS 语法检查
python -m py_compile core.py updater.py accounts.py app.py tools/build_releases.py
Get-ChildItem web/*.js | ForEach-Object { node --check $_.FullName }

# 2) 运行核心自动化测试
python tests/test_v7_release_lifecycle.py
python tests/test_v7_onboarding_guide.py
python tests/test_v7_fx_live.py
python tests/test_v7_auth_news.py
python tests/test_accounts.py

# 3) 审美与代码纪律审查（要求总分 >= 90 / 100）
python tools/review.py
```

## 5. 发版与双平台构建流程

1. 更新 `CHANGELOG.md` 与 `VERSION.json` 的 `notes`。
2. 执行构建脚本（可用 `--bump patch|minor|major` 自动递增版本号）：

```powershell
python tools/build_releases.py
# 或递增小版本并打包：
python tools/build_releases.py --bump patch
```

产物位于 `dist/releases/`：
- `外贸工作台-Pro-vX.Y.Z-Windows-x64.zip`（Windows 全量安装包）
- `外贸工作台-Pro-vX.Y.Z-macOS-AppleSilicon.zip`（MacBook M 系列安装包）
- `外贸工作台-Pro-vX.Y.Z-UpdatePatch.zip`（轻量离线热更新补丁包）
- `release-manifest.json`（含版本号、发布说明、各包文件名与 SHA-256 校验值）

3. 执行跨平台打包与独立 EXE 冒烟测试：

```powershell
python tests/test_v7_crossplatform_packaging.py
```

4. **双仓库发布架构（私有源码 + 公开无源码安装包）**：
   - 私有源码仓库：`https://github.com/AndrewTang1103/tradedesk-pro.git`（仅存放源码，`main` 分支）
   - 无源码公开分发仓库：`https://github.com/AndrewTang1103/tradedesk-pro-releases`（Public，仅存放 `README.md` 与 GitHub Releases 二进制资产，零源码）
   - 客户端预置的官方在线更新清单地址：
     `https://github.com/AndrewTang1103/tradedesk-pro-releases/releases/latest/download/release-manifest.json`
   - **本地一键创建公开库并发布**：
     ```powershell
     $env:GITHUB_TOKEN = "ghp_你的Token"
     python tools/publish_release.py --create-repo   # 首次创建公开库并上传当前版本
     python tools/publish_release.py                 # 后续发版上传
     ```
   - **GitHub Actions 全自动发布**：在私有仓库 `Settings → Secrets and variables → Actions` 配置 `RELEASE_PUSH_TOKEN`（需对公开仓库有写入权限），之后每次推送 `vX.Y.Z` Tag 将自动触发 `.github/workflows/release.yml` 构建 Windows x64 + 原生 Apple Silicon `.dmg` 并以纯 ASCII 资产文件名发布到公开仓库。

## 6. 客户现场更新方式

- **方式 A（开箱自动在线更新，推荐）**：安装包默认已预置官方公开 `release-manifest.json` 地址并开启启动静默检查；发现新版后左下角版本号会高亮提示 `新版可用`，点击「版本与在线更新 → 一键下载并应用更新」即可升级（Windows `--onedir` 完整包自动暂存并同步替换 `.exe` 与 `_internal/`，自动重启生效）。
- **方式 B（离线 `.zip` 补丁/完整包升级）**：无外网环境直接上传 `UpdatePatch.zip` 或完整发行包 `.zip`，系统自动完成：
  1. 校验压缩包结构并拦截路径穿越；
  2. 自动备份 `data/inquiries.db` 至 `data/backups/pre_update_*.db`；
  3. 仅更新程序文件（保护 `data/`、`config.json`、`secrets.bin`）；
  4. 写入 `data/update_history.json` 审计记录。
- **方式 C（覆盖重装）**：直接运行新版 Windows/macOS 安装脚本，已有用户数据目录完整保留。
