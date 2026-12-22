# -*- coding: utf-8 -*-
"""外贸工作台 Pro · 无源码公开 GitHub Releases 发布工具。

设计目标：
- 源码仓库（tradedesk-pro）保持 Private 保密；
- 发行包仓库（tradedesk-pro-releases）保持 Public，仅含 README.md 与 Releases 资产（零源码）；
- 所有上传到 GitHub Releases 的资产文件名均转换为纯 ASCII，防止中文文件名被剥离导致下载链接失效；
- 自动生成公开版 release-manifest.json（含完整公网绝对下载 URL、大小与 SHA-256）。

用法：
  # 预览（不联网，生成 dist/releases_public/ 供核验）：
  python tools/publish_release.py --dry-run

  # 首次一键创建公开仓库并上传当前版本：
  $env:GITHUB_TOKEN = "ghp_你的Token"
  python tools/publish_release.py --create-repo

  # 后续发版上传：
  $env:GITHUB_TOKEN = "ghp_你的Token"
  python tools/publish_release.py
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELEASES_DIR = ROOT / "dist" / "releases"
STAGE_PUBLIC_DIR = ROOT / "dist" / "releases_public"
VERSION_FILE = ROOT / "VERSION.json"
DEFAULT_REPO = "AndrewTang1103/tradedesk-pro-releases"

PUBLIC_README = """# 外贸工作台 Pro · 官方发布与在线更新通道

本仓库为 **外贸工作台 Pro（TradeDesk Pro）** 的无源码公开安装包与在线更新分发仓库。

- **不含任何业务源代码**（主代码仓库私有保管）。
- 仅供已获取软件包的客户与团队成员下载最新安装包及自动在线升级。

## 在线更新清单地址

```text
https://github.com/{repo}/releases/latest/download/release-manifest.json
```

已安装软件的用户只需打开客户端，点击左下角版本号 → **「版本与在线更新」**，即可一键检测并无损升级（升级前自动备份 `data/inquiries.db`，严格保留账号、授权码与客户资料）。

## 发行包说明

- `TradeDesk-Pro-vX.Y.Z-Windows-x64.zip`：Windows 10/11 (64位) 免解压高速客户端完整包（含 `一键安装到本机.bat`）
- `TradeDesk-Pro-vX.Y.Z-macOS-AppleSilicon.zip`：MacBook M 系列 (Apple Silicon) 安装包
- `TradeDesk-Pro-vX.Y.Z-UpdatePatch.zip`：轻量离线热更新补丁包（适用于源码版 / macOS 原地升级）
"""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _load_version_meta() -> dict:
    if VERSION_FILE.exists():
        return json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    return {"version": "7.2.4", "channel": "stable", "build_date": datetime.now().strftime("%Y-%m-%d"), "notes": []}


def prepare_public_assets(repo: str, tag: str, version: str | None = None, releases_dir: Path | None = None, out_dir: Path | None = None) -> tuple[Path, dict]:
    """将 dist/releases 中的产物整理为纯 ASCII 命名并生成含绝对公网 URL 的 release-manifest.json。"""
    meta = _load_version_meta()
    ver = str(version or meta.get("version") or "7.2.4").strip().lstrip("vV")
    rel_dir = Path(releases_dir or RELEASES_DIR)
    pub_dir = Path(out_dir or STAGE_PUBLIC_DIR)
    if pub_dir.exists():
        shutil.rmtree(pub_dir)
    pub_dir.mkdir(parents=True, exist_ok=True)

    mapping = [
        ("windows", f"外贸工作台-Pro-v{ver}-Windows-x64.zip", f"TradeDesk-Pro-v{ver}-Windows-x64.zip"),
        ("macos", f"外贸工作台-Pro-v{ver}-macOS-AppleSilicon.zip", f"TradeDesk-Pro-v{ver}-macOS-AppleSilicon.zip"),
        ("patch", f"外贸工作台-Pro-v{ver}-UpdatePatch.zip", f"TradeDesk-Pro-v{ver}-UpdatePatch.zip"),
    ]
    assets: dict[str, dict] = {}
    base_dl = f"https://github.com/{repo}/releases/download/{tag}"

    for key, src_zh, dst_ascii in mapping:
        src = rel_dir / src_zh
        if not src.exists():
            alt = rel_dir / dst_ascii
            if alt.exists():
                src = alt
            else:
                continue
        dst = pub_dir / dst_ascii
        shutil.copy2(src, dst)
        assets[key] = {
            "filename": dst_ascii,
            "url": f"{base_dl}/{dst_ascii}",
            "size": dst.stat().st_size,
            "sha256": _sha256_file(dst),
        }

    # 如存在 macOS 原生 .dmg（如 CI 产出），一并收入
    for dmg in sorted(rel_dir.glob("*.dmg")):
        ascii_dmg = f"TradeDesk-Pro-v{ver}-macOS-AppleSilicon.dmg" if not dmg.name.isascii() else dmg.name
        dst = pub_dir / ascii_dmg
        shutil.copy2(dmg, dst)
        assets["macos_dmg"] = {
            "filename": ascii_dmg,
            "url": f"{base_dl}/{ascii_dmg}",
            "size": dst.stat().st_size,
            "sha256": _sha256_file(dst),
        }
        break

    if not assets:
        raise FileNotFoundError(f"在 {rel_dir} 中未找到版本 v{ver} 的任何发行包，请先运行 python tools/build_releases.py")

    manifest = {
        "version": ver,
        "channel": str(meta.get("channel") or "stable"),
        "build_date": str(meta.get("build_date") or datetime.now().strftime("%Y-%m-%d")),
        "min_compatible_db": str(meta.get("min_compatible_db") or "7.0.0"),
        "notes": meta.get("notes") if isinstance(meta.get("notes"), list) else [],
        "repo": repo,
        "tag": tag,
        "assets": assets,
    }
    manifest_path = pub_dir / "release-manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest_path, manifest


def _gh_request(method: str, url: str, token: str, payload: dict | bytes | None = None, content_type: str = "application/json", timeout: int = 60):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "TradeDeskPro-Publisher/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if isinstance(payload, dict):
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif isinstance(payload, (bytes, bytearray)):
        data = bytes(payload)
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw.decode("utf-8")) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {"raw": raw.decode("utf-8", "replace")}
        return e.code, body


def _ensure_public_repo(repo: str, token: str, create_repo: bool) -> None:
    st, info = _gh_request("GET", f"https://api.github.com/repos/{repo}", token)
    if st == 200:
        if info.get("private"):
            raise RuntimeError(f"安全拦截：目标仓库 {repo} 是私有仓库！为防止误发布，请指定无源码的公开仓库。")
        print(f"==> 已确认目标公开仓库：{repo}")
        return
    if st == 404 and create_repo:
        owner, name = repo.split("/", 1)
        print(f"==> 目标仓库 {repo} 不存在，正在创建无源码公开仓库…")
        cst, cinfo = _gh_request("POST", "https://api.github.com/user/repos", token, {
            "name": name,
            "description": "外贸工作台 Pro（TradeDesk Pro）官方无源码安装包与在线更新通道",
            "private": False,
            "auto_init": False,
            "has_issues": False,
            "has_wiki": False,
            "has_projects": False,
        })
        if cst not in (200, 201):
            raise RuntimeError(f"创建公开仓库失败 ({cst})：{cinfo}")
        # 写入纯说明 README.md（无任何源码）
        readme_b64 = base64.b64encode(PUBLIC_README.format(repo=repo).encode("utf-8")).decode("ascii")
        rst, rinfo = _gh_request("PUT", f"https://api.github.com/repos/{repo}/contents/README.md", token, {
            "message": "chore: initialize public releases repository README",
            "content": readme_b64,
        })
        if rst not in (200, 201):
            print(f"    [提示] 写入 README.md 返回 {rst}：{rinfo}")
        print(f"==> 公开仓库已创建：https://github.com/{repo}")
        return
    raise RuntimeError(f"无法访问目标仓库 {repo} ({st})：{info}。如仓库尚未创建，请加上 --create-repo 参数。")


def _upload_release(repo: str, tag: str, token: str, pub_dir: Path, manifest: dict) -> str:
    notes_md = "\n".join(f"- {n}" for n in (manifest.get("notes") or []))
    body_md = (
        f"## 外贸工作台 Pro v{manifest['version']} ({manifest['build_date']})\n\n"
        f"### 更新内容\n{notes_md or '- 常规优化与稳定性提升'}\n\n"
        f"### 升级方式\n"
        f"- **已安装用户**：打开软件点击左下角版本号 →「版本与在线更新」→「立即检查更新 → 一键下载并应用更新」。\n"
        f"- **全新安装**：Windows 下载 `Windows-x64.zip` 解压后运行「一键安装到本机.bat」；MacBook M 系列下载 `macOS-AppleSilicon.zip`。\n"
    )
    st, rel = _gh_request("GET", f"https://api.github.com/repos/{repo}/releases/tags/{tag}", token)
    if st == 200 and rel.get("id"):
        print(f"==> 复用已存在的 Release {tag}，清理同名旧资产…")
        for ex in rel.get("assets") or []:
            if (pub_dir / str(ex.get("name") or "")).exists():
                _gh_request("DELETE", f"https://api.github.com/repos/{repo}/releases/assets/{ex['id']}", token)
    else:
        st, rel = _gh_request("POST", f"https://api.github.com/repos/{repo}/releases", token, {
            "tag_name": tag,
            "name": f"TradeDesk Pro v{manifest['version']}",
            "body": body_md,
            "draft": False,
            "prerelease": False,
        })
        if st not in (200, 201):
            raise RuntimeError(f"创建 Release {tag} 失败 ({st})：{rel}")
        print(f"==> 已创建 Release：{rel.get('html_url')}")

    upload_base = str(rel["upload_url"]).split("{", 1)[0]
    for fp in sorted(pub_dir.iterdir()):
        if not fp.is_file():
            continue
        q = urllib.parse.urlencode({"name": fp.name})
        ctype = "application/json" if fp.suffix == ".json" else "application/octet-stream"
        print(f"    上传资产 {fp.name} ({fp.stat().st_size / 1024 / 1024:.2f} MB)…")
        ust, uinfo = _gh_request("POST", f"{upload_base}?{q}", token, fp.read_bytes(), content_type=ctype, timeout=300)
        if ust not in (200, 201):
            raise RuntimeError(f"上传 {fp.name} 失败 ({ust})：{uinfo}")
    return str(rel.get("html_url") or f"https://github.com/{repo}/releases/tag/{tag}")


def main() -> int:
    meta = _load_version_meta()
    default_tag = f"v{meta.get('version') or '7.2.4'}"
    ap = argparse.ArgumentParser(description="发布外贸工作台 Pro 发行包至无源码公开 GitHub Releases 仓库")
    ap.add_argument("--repo", default=DEFAULT_REPO, help=f"公开 Releases 仓库 (默认 {DEFAULT_REPO})")
    ap.add_argument("--tag", default=default_tag, help=f"Release 标签 (默认 {default_tag})")
    ap.add_argument("--token", default="", help="GitHub Personal Access Token（建议改用环境变量 GITHUB_TOKEN）")
    ap.add_argument("--create-repo", action="store_true", help="目标公开仓库不存在时自动创建")
    ap.add_argument("--dry-run", action="store_true", help="仅整理 ASCII 产物与生成 release-manifest.json，不联网上传")
    args = ap.parse_args()

    manifest_path, manifest = prepare_public_assets(args.repo, args.tag)
    print(f"==> 已整理公开分发资产（目录：{STAGE_PUBLIC_DIR}）")
    print(f"    版本：{manifest['version']} · 资产数：{len(manifest['assets'])}")
    print(f"    清单：{manifest_path}")
    for k, a in manifest["assets"].items():
        print(f"    - [{k}] {a['filename']} -> {a['url']} (sha256={a['sha256'][:12]}…)")

    if args.dry_run:
        print("==> dry-run 完成（未执行网络请求）。")
        return 0

    token = (args.token or os.environ.get("GITHUB_TOKEN") or os.environ.get("RELEASE_PUSH_TOKEN") or "").strip()
    if not token:
        print("[错误] 缺少 GitHub Token。请先设置环境变量 GITHUB_TOKEN（需 repo 权限）后再运行。", file=sys.stderr)
        return 2

    _ensure_public_repo(args.repo, token, args.create_repo)
    html_url = _upload_release(args.repo, args.tag, token, STAGE_PUBLIC_DIR, manifest)
    latest_manifest = f"https://github.com/{args.repo}/releases/latest/download/release-manifest.json"
    print(f"\n==> 发布成功！Release 页面：{html_url}")
    print(f"==> 客户端自动更新地址：{latest_manifest}")

    try:
        vst, vdata = _gh_request("GET", latest_manifest, "")
        if vst == 200 and str(vdata.get("version") or "") == manifest["version"]:
            print(f"==> 公网回验通过：latest release-manifest.json 已返回 v{vdata['version']}。")
        else:
            print(f"==> [提示] 公网回验返回 HTTP {vst}（GitHub CDN 同步通常有数秒延迟，稍后刷新即可）。")
    except Exception as e:
        print(f"==> [提示] 公网回验跳过：{e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
