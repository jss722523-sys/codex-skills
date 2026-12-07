#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ego 版详情核验：读 pool.json 里的 id，产出 details.json（评分、评论、商品卡占比、7 天日销量、必要时近30天销量）。

用法：
  py detail_ego.py --pool <OUTDIR>/pool.json --out <OUTDIR>/details.json [--limit 40] [--start 0]

输出结构与 bsk 版一致，th_merge.py 直接可用。
"""
import argparse
import json
import os
import subprocess
import sys
import time

EGO = os.environ.get("EGO_BIN", "ego-browser")
HERE = os.path.dirname(os.path.abspath(__file__))
MODULE = os.path.join(HERE, "ego_detail.mjs").replace("\\", "/")

RUNNER = """const fs = await import("node:fs/promises");
const mod = await import(%(module)s);
const cfg = %(cfg)s;
const res = await mod.run(cfg);
await fs.writeFile(%(raw)s, JSON.stringify(res), "utf8");
console.log("DONE rows=" + res.rows.length);
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--limit", type=int, default=0, help="0=全部")
    ap.add_argument("--timeout", type=int, default=7200)
    ap.add_argument("--space-id", type=int, default=None, help="显式覆盖 ego TaskSpace；默认使用 workbuddy")
    ap.add_argument("--driver", default="ego", choices=["ego", "bsk"], help="浏览器驱动：ego（内部默认）或 bsk（学员环境）")
    ap.add_argument("--browser", default="", help="bsk 用：指定 browser id 或 label；留空用唯一已连接的浏览器")
    args = ap.parse_args()

    pool = json.load(open(args.pool, encoding="utf-8"))
    items = pool["items"] if isinstance(pool, dict) else pool
    ids = [str(x["id"]) for x in items]
    ids = ids[args.start: args.start + args.limit] if args.limit else ids[args.start:]
    if not ids:
        print("没有待核验 id")
        sys.exit(2)
    print("待核验 %d 个（start=%d limit=%d）" % (len(ids), args.start, args.limit), flush=True)

    t0 = time.time()
    if args.driver == "bsk":
        from bsk_driver import Bsk, BskError
        import bsk_detail_collect
        bsk = Bsk()
        try:
            bsk.start(browser=args.browser or None, name="fastmoss-detail")
            rows = bsk_detail_collect.collect(ids, bsk, progress=True)
        except BskError as exc:
            print("bsk 详情核验失败 [%s] %s" % (exc.code, exc))
            sys.exit(1)
        finally:
            bsk.stop()
        debug = {}
    else:
        work = os.path.abspath(args.out) + ".ego"
        os.makedirs(work, exist_ok=True)
        runner = os.path.join(work, "run.mjs")
        raw_path = os.path.join(work, "raw.json")
        cfg = {"ids": ids, "page": "p1", "progress": True, "spaceId": args.space_id}
        with open(runner, "w", encoding="utf-8") as fh:
            fh.write(RUNNER % {
                "module": json.dumps("file:///" + MODULE),
                "cfg": json.dumps(cfg, ensure_ascii=False),
                "raw": json.dumps(raw_path.replace("\\", "/")),
            })
        with open(runner, "rb") as stdin:
            proc = subprocess.run([EGO, "nodejs"], stdin=stdin, capture_output=True, timeout=args.timeout)
        out = (proc.stdout or b"").decode("utf-8", "replace")
        err = (proc.stderr or b"").decode("utf-8", "replace")
        if proc.returncode != 0 or not os.path.exists(raw_path):
            print("ego 详情核验失败 rc=%s" % proc.returncode)
            print(out[-800:])
            print(err[-800:])
            sys.exit(1)
        for line in out.strip().splitlines()[-5:]:
            print("  " + line)
        res = json.load(open(raw_path, encoding="utf-8"))
        rows = res["rows"]
        debug = res.get("debug", {}) or {}
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=1)

    ok = sum(1 for r in rows if r.get("days"))
    ms = debug.get("perProductMs") or [int(r.get("elapsed_ms") or 0) for r in rows]
    print("完成 %d 个 | 有 7 天序列 %d | 平均 %.1f 秒/品 | 总计 %.0f 秒" % (
        len(rows), ok, (sum(ms) / len(ms) / 1000) if ms else 0, time.time() - t0))
    if debug.get("firstChartKeys"):
        print("chart_list key 示例:", debug["firstChartKeys"])
    bad = [r for r in rows if r.get("error")]
    if bad:
        print("异常 %d 个，前 3 个：" % len(bad))
        for r in bad[:3]:
            print("  ", r["product_id"], r["error"])
    print("saved:", args.out)


if __name__ == "__main__":
    main()
