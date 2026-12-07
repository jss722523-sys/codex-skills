#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ego 版 1688 以图搜款：批量上传本地商品图，抓货源卡片。

用法：
  py imgsearch_ego.py <pid1> <img1> [<pid2> <img2> ...]
  py imgsearch_ego.py --pairs pairs.json --out out.ndjson

输出 ndjson：每行 `pid \\t img \\t {"cap":false,"n":60,"c":[{id,txt,img}...],"ms":...}`
结构与 bsk 版一致，`th_1688_merge` / 打分脚本直接可用。
已采过的 pid 自动跳过（断点续跑）。
"""
import argparse
import json
import os
import subprocess
import sys
import time

EGO = os.environ.get("EGO_BIN", "ego-browser")
HERE = os.path.dirname(os.path.abspath(__file__))
MODULE = os.path.join(HERE, "ego_1688_imgsearch.mjs").replace("\\", "/")

RUNNER = """const fs = await import("node:fs/promises");
const mod = await import(%(module)s);
const cfg = %(cfg)s;
const res = await mod.run(cfg);
await fs.writeFile(%(raw)s, JSON.stringify(res), "utf8");
console.log("DONE " + res.rows.length);
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pairs", nargs="*", help="pid img pid img ...")
    ap.add_argument("--pairs-file", dest="pairs_file", default=None, help="JSON 文件：[{\"pid\":..,\"img\":..}]")
    ap.add_argument("--out", default="D:/codex/TK分析/_work/1688_ego.ndjson")
    ap.add_argument("--gap-ms", type=int, default=12000, help="品间间隔；1688 连续图搜极易触发滑块，实测 3 秒间隔两次就被拦，建议 >=12 秒")
    ap.add_argument("--timeout", type=int, default=7200)
    ap.add_argument("--space-id", type=int, default=None, help="显式覆盖 ego TaskSpace；默认使用 workbuddy")
    ap.add_argument("--driver", default="ego", choices=["ego", "bsk"], help="浏览器驱动：ego（内部默认）或 bsk（学员环境）")
    ap.add_argument("--browser", default="", help="bsk 用：指定 browser id 或 label；留空用唯一已连接的浏览器")
    args = ap.parse_args()

    if args.pairs_file:
        items = json.load(open(args.pairs_file, encoding="utf-8"))
        todo = [(str(x["pid"]), x["img"]) for x in items]
    else:
        raw = args.pairs
        todo = list(zip(raw[0::2], raw[1::2]))
    if not todo:
        print("没有输入")
        sys.exit(2)

    # 只把「已拿到卡片」的当完成；出错/风控的下一轮重试
    done = set()
    if os.path.exists(args.out):
        with open(args.out, encoding="utf-8") as fh:
            for line in fh:
                parts = line.split("\t", 2)
                if len(parts) < 3:
                    continue
                try:
                    js = json.loads(parts[2])
                except Exception:
                    continue
                if (js.get("n") or 0) > 0:
                    done.add(parts[0])
    todo = [(p, i) for p, i in todo if p not in done]
    if not todo:
        print("全部已采集，跳过")
        return
    missing = [i for _, i in todo if not os.path.exists(i)]
    if missing:
        print("图片不存在，先停下：")
        for m in missing[:5]:
            print("  ", m)
        sys.exit(2)

    cfg = {"pairs": [{"pid": p, "img": i.replace("\\", "/")} for p, i in todo],
           "gapMs": args.gap_ms, "progress": True, "page": "p1",
           "spaceId": args.space_id}
    t0 = time.time()
    if args.driver == "bsk":
        from bsk_driver import Bsk, BskError
        import bsk_img_candidates
        bsk = Bsk()
        try:
            bsk.start(browser=args.browser or None, name="fastmoss-1688-imgsearch")
            rows = bsk_img_candidates.search_many(bsk, todo, gap_ms=args.gap_ms, progress=True)
        except BskError as exc:
            print("bsk 图搜失败 [%s] %s" % (exc.code, exc))
            sys.exit(1)
        finally:
            bsk.stop()
    else:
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
        with open(runner, "rb") as stdin:
            proc = subprocess.run([EGO, "nodejs"], stdin=stdin, capture_output=True, timeout=args.timeout)
        out = (proc.stdout or b"").decode("utf-8", "replace")
        err = (proc.stderr or b"").decode("utf-8", "replace")
        for line in out.strip().splitlines()[-6:]:
            print("  " + line)
        if proc.returncode != 0 or not os.path.exists(raw_path):
            print("ego 图搜失败 rc=%s" % proc.returncode)
            print(err[-600:])
            sys.exit(1)
        rows = json.load(open(raw_path, encoding="utf-8"))["rows"]
    with open(args.out, "a", encoding="utf-8") as fh:
        for r in rows:
            payload = {k: r.get(k) for k in ("cap", "n", "c", "ms", "error") if r.get(k) is not None}
            fh.write("%s\t%s\t%s\n" % (r["pid"], r["img"], json.dumps(payload, ensure_ascii=False)))

    ok = sum(1 for r in rows if r.get("n"))
    capped = sum(1 for r in rows if r.get("cap"))
    print("完成 %d | 有卡片 %d | 风控 %d | 用时 %.0f 秒" % (len(rows), ok, capped, time.time() - t0))
    for r in rows:
        if r.get("error"):
            print("  异常:", r["pid"], r["error"])
    print("saved:", args.out)


if __name__ == "__main__":
    main()
