"""批处理文件格式检查：Windows 的 cmd 只认 CRLF 换行，
只有 LF 时中文行会被切碎，出现“不是内部或外部命令”的报错。"""
import glob, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
bad = []
files = glob.glob(os.path.join(ROOT, "*.bat")) + glob.glob(os.path.join(ROOT, "**", "*.bat"), recursive=True)
files = sorted(set(files))
for f in files:
    b = open(f, "rb").read()
    name = os.path.relpath(f, ROOT)
    if b.startswith(b"\xef\xbb\xbf"):
        bad.append(name + "：开头有 BOM")
    if b.count(b"\n") != b.count(b"\r\n"):
        bad.append(name + "：存在只有 LF 的换行")
    try:
        txt = b.decode("utf-8")
    except UnicodeDecodeError:
        bad.append(name + "：不是 UTF-8")
        continue
    lines = txt.splitlines()
    if any(ord(c) > 127 for c in txt) and (len(lines) < 2 or "chcp 65001" not in lines[1]):
        bad.append(name + "：含中文但第二行不是 chcp 65001")
print(f"检查 {len(files)} 个 .bat")
for x in bad: print("  ✗", x)
if bad: sys.exit(1)
print("全部通过")
