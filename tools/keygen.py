# -*- coding: utf-8 -*-
"""外贸工作台 Pro · 商业授权码签发工具。
用法：
  python tools/keygen.py --machine TD-XXXX-XXXX-XXXX --edition enterprise --seats 50 --days 365 --customer "示例外贸公司"
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import commercial  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="生成外贸工作台 Pro 商业授权码")
    ap.add_argument("--machine", default="*", help="目标机器码（填 * 表示通用授权码）")
    ap.add_argument("--edition", default="enterprise", choices=("standard", "pro", "enterprise"), help="软件版本")
    ap.add_argument("--seats", type=int, default=50, help="允许最大用户坐席数")
    ap.add_argument("--days", type=int, default=365, help="有效天数（<=0 表示永久授权）")
    ap.add_argument("--customer", default="", help="授权单位名称")
    args = ap.parse_args()

    key = commercial.issue_license(
        machine=args.machine,
        edition=args.edition,
        seats=args.seats,
        days=args.days,
        customer=args.customer,
    )
    chk = commercial.verify_license_key(key, None if args.machine == "*" else args.machine)
    print("\n=== 外贸工作台 Pro · 授权码已签发 ===")
    print("授权单位:", args.customer or "通用")
    print("版本 / 坐席:", commercial.EDITIONS.get(args.edition), "/", args.seats)
    print("绑定机器:", args.machine)
    print("有效期至:", chk["payload"]["exp"])
    print("\n授权码（复制整行）：\n" + key + "\n")


if __name__ == "__main__":
    main()
