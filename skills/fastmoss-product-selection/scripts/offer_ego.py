#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""1688 offer 详情核验（bsk 通道）：逐条打开 detail.1688.com，取标题/价格/起批/供应商文本。

输出与内部版同构：{pid, url, title, h1, blocked, imgs, text, error, ms}
用法：
  py scripts/offer_ego.py --pairs offer_pairs.json --out offer_details.json
pairs 文件形如 [{"pid": "<FastMoss商品ID>", "url": "https://detail.1688.com/offer/<id>.html"}, ...]
"""
from __future__ import annotations

import argparse
import json
import sys

from bsk_driver import Bsk, BskError
from bsk_offer_collect import fetch_one


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--wait-ms", type=int, default=2500)
    ap.add_argument("--gap-ms", type=int, default=1200)
    args = ap.parse_args()

    pairs = json.loads(open(args.pairs, encoding="utf-8").read())
    if isinstance(pairs, dict):
        pairs = pairs.get("pairs") or pairs.get("items") or []
    bsk = Bsk()
    out = []
    for i, item in enumerate(pairs, 1):
        rec = fetch_one(bsk, str(item.get("pid")), item["url"], wait_ms=args.wait_ms)
        out.append(rec)
        print("  %d/%d %s %s" % (i, len(pairs), item.get("pid"),
                                 "blocked" if rec.get("blocked") else (rec.get("error") or "ok")), flush=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print("wrote %s (%d)" % (args.out, len(out)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BskError as exc:
        print("bsk error: %s" % exc)
        sys.exit(2)
