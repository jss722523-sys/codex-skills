#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ego 版 1688 offer 详情核验：逐条打开取标题/价格/起批/供应商文本。

用法：
  py offer_ego.py --pairs <pairs.json> --out <offer_details.json>
  pairs.json: [{"pid": "...", "url": "https://detail.1688.com/offer/xxx.html"}, ...]

输出与 bsk 版一致（`pid/url/title/h1/blocked/imgs/text`），可被七维打分与出表脚本直接读。
已核验且未 blocked 的 pid 自动跳过。
"""
import argparse
import json
import os
import subprocess
import sys
import time

EGO = os.environ.get("EGO_BIN", "ego-browser")
HERE = os.path.dirname(os.path.abspath(__file__))
MODULE = os.path.join(HERE, "ego_1688_offer.mjs").replace("\\", "/")

RUNNER = """const fs = await import("node:fs/promises");
const mod = await import(%(module)s);
const cfg = %(cfg)s;
const res = await mod.run(cfg);
await fs.writeFile(%(raw)s, JSON.stringify(res), "utf8");
console.log("DONE " + res.rows.length);
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--wait-ms", type=int, default=3000)
    ap.add_argument("--gap-ms", type=int, default=1200)
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--space-id", type=int, default=None, help="显式覆盖 ego TaskSpace；默认使用 workbuddy")
    args = ap.parse_args()

    pairs = json.load(open(args.pairs, encoding="utf-8"))
    done = {}
    if os.path.exists(args.out):
        for r in json.load(open(args.out, encoding="utf-8")):
            done[str(r.get("pid"))] = r
    todo = [p for p in pairs if not (str(p["pid"]) in done and not done[str(p["pid"])].get("blocked"))]
    if not todo:
        print("全部已核验，跳过")
        return
    print("待核验 %d 条（已有 %d 条）" % (len(todo), len(done)), flush=True)

    cfg = {"pairs": [{"pid": str(p["pid"]), "url": p["url"]} for p in todo],
           "waitMs": args.wait_ms, "gapMs": args.gap_ms, "progress": True, "page": "p1",
           "spaceId": args.space_id}
    work = os.path.abspath(args.out) + ".ego"
    os.makedirs(work, exist_ok=True)
    runner = os.path.join(work, "run.mjs")
    raw_path = os.path.join(work, "raw.json")
    with open(runner, "w", encoding="utf-8") as fh:
        fh.write(RUNNER % {
            "module": json.dumps("file:///" + MODULE),
            "cfg": json.dumps(cfg, ensure_ascii=False),
            "raw": json.dumps(raw_path.replace("\\", "/")),
        })

    t0 = time.time()
    with open(runner, "rb") as stdin:
        proc = subprocess.run([EGO, "nodejs"], stdin=stdin, capture_output=True, timeout=args.timeout)
    out = (proc.stdout or b"").decode("utf-8", "replace")
    err = (proc.stderr or b"").decode("utf-8", "replace")
    for line in out.strip().splitlines()[-6:]:
        print("  " + line)
    if proc.returncode != 0 or not os.path.exists(raw_path):
        print("ego offer 核验失败 rc=%s" % proc.returncode)
        print(err[-600:])
        sys.exit(1)

    for r in json.load(open(raw_path, encoding="utf-8"))["rows"]:
        done[str(r["pid"])] = r
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(list(done.values()), fh, ensure_ascii=False, indent=1)

    blocked = sum(1 for r in done.values() if r.get("blocked"))
    print("累计 %d 条 | 被拦 %d | 用时 %.0f 秒" % (len(done), blocked, time.time() - t0))
    print("saved:", args.out)


if __name__ == "__main__":
    main()
