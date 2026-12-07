#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ego 版候选采集：销量榜 → 新品榜 →（缺额）热推榜 → 去重。

与 collect_candidates.py（bsk 版）输出结构一致，可被 th_merge.py / th_judge.py 直接消费。
区别：所有页面动作在一个 ego node 进程内跑完，不再每次 evaluate 启一个进程。

用法：
  py collect_candidates_ego.py --region UK --category 时尚配件 --target 20 --out pool.json
  py collect_candidates_ego.py --region UK --target 8 --include-hot --hot-pages 1 --out pool.json

前置：ego lite 已打开，空间名 workbuddy（由 ego_collect.mjs 解析），FastMoss 已登录。
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect_candidates import MODE_PRESETS, TARGET_FULL_THRESHOLD, REGION_LABEL, resolve_mode, merge

EGO = os.environ.get("EGO_BIN", "ego-browser")
HERE = os.path.dirname(os.path.abspath(__file__))
MODULE = os.path.join(HERE, "ego_collect.mjs").replace("\\", "/")

RUNNER = """const fs = await import("node:fs/promises");
const mod = await import(%(module)s);
const cfg = %(cfg)s;
const res = await mod.run(cfg);
await fs.writeFile(%(raw)s, JSON.stringify(res), "utf8");
console.log(JSON.stringify({ ok: true,
  sales: res.sales.rows.length, news: res.news.rows.length,
  hot: (res.hot.rows || []).length }));
"""


def pct(msg):
    print(msg, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", required=True)
    ap.add_argument("--country", default="")
    ap.add_argument("--category", default="时尚配件")
    ap.add_argument("--target", type=int, default=20)
    ap.add_argument("--mode", default="auto", choices=["auto", "speed", "full"])
    ap.add_argument("--sales-pages", type=int, default=None)
    ap.add_argument("--new-pages", type=int, default=0)
    ap.add_argument("--new-stop-below", type=float, default=None)
    ap.add_argument("--include-hot", action="store_true")
    ap.add_argument("--hot-pages", type=int, default=None)
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--space-id", type=int, default=None, help="显式覆盖 ego TaskSpace；默认使用 workbuddy")
    ap.add_argument("--driver", default="ego", choices=["ego", "bsk"], help="浏览器驱动：ego（内部默认）或 bsk（学员环境）")
    ap.add_argument("--browser", default="", help="bsk 用：指定 browser id 或 label；留空用唯一已连接的浏览器")
    ap.add_argument("--probe", default="", help="bsk 用：把当页 observe/HTML 落盘到该目录，便于首次标定选择器")
    ap.add_argument("--out", default="candidates_pool.json")
    args = ap.parse_args()

    R = args.region.upper()
    country = args.country or REGION_LABEL.get(R, "")
    if not country:
        print("缺少国家按钮文字，请用 --country 指定（如 英国）")
        sys.exit(2)

    mode, reason, preset = resolve_mode(args)
    sales_pages = preset["sales_pages"]
    new_stop = preset["new_stop_below"]
    include_hot = args.include_hot or args.hot_pages is not None
    hot_pages = args.hot_pages if args.hot_pages is not None else (3 if include_hot else 0)

    pct("站点 %s（界面按钮：%s）| 类目 %s" % (R, country, args.category))
    pct("模式 %s（%s）| 销量榜 %s 页 / 新品榜 stop_below %s / 热推榜 %s" % (
        mode, reason,
        "全部" if sales_pages == 0 else sales_pages,
        new_stop if new_stop else "关闭",
        ("全部页" if hot_pages == 0 else "%s 页" % hot_pages) if include_hot else "不跑（默认）"))

    cfg = {
        "region": R,
        "country": country,
        "category": args.category,
        "salesPages": sales_pages,
        "newPages": args.new_pages,
        "newStopBelow": new_stop,
        "includeHot": include_hot,
        "hotPages": hot_pages,
        "page": "p1",
        "spaceId": args.space_id,
    }
    t0 = time.time()
    if args.driver == "bsk":
        from bsk_driver import Bsk, BskError
        import bsk_rank_collect
        bsk = Bsk()
        try:
            bsk.start(browser=args.browser or None, name="fastmoss-collect")
            pct("启动 bsk 采集（session %s）…" % bsk.session)
            res = bsk_rank_collect.collect(cfg, bsk, probe_dir=args.probe or None)
        except BskError as exc:
            print("bsk 采集失败 [%s] %s" % (exc.code, exc))
            sys.exit(1)
        finally:
            bsk.stop()
        pct("bsk 返回（%.0f 秒）" % (time.time() - t0))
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
        pct("启动 ego 采集（一个进程跑完三个榜）…")
        with open(runner, "rb") as stdin:
            proc = subprocess.run([EGO, "nodejs"], stdin=stdin, capture_output=True, timeout=args.timeout)
        out = (proc.stdout or b"").decode("utf-8", "replace")
        err = (proc.stderr or b"").decode("utf-8", "replace")
        if proc.returncode != 0 or not os.path.exists(raw_path):
            print("ego 采集失败 rc=%s" % proc.returncode)
            print(out[-800:])
            print(err[-800:])
            sys.exit(1)
        pct("ego 返回 %s（%.0f 秒）" % (out.strip().splitlines()[-1] if out.strip() else "-", time.time() - t0))
        res = json.load(open(raw_path, encoding="utf-8"))
    for entry in res.get("log", []):
        if "pages" in entry:
            pct("  [%s] %s 页 %s 条 | 停止原因 %s" % (entry["list"], entry["pages"], entry["rows"], entry.get("stop", "")))
        elif "page" in entry:
            pct("  [%s] 第 %s 页 %s 条 | %s" % (entry["list"], entry["page"], entry["items"], entry["window"]))
        else:
            pct("  [%s] 点国家=%s 点类目=%s | 已选=%s | 行数=%s" % (
                entry["list"], entry["clickCountry"], entry["clickCategory"],
                entry.get("picked", "")[:50], entry["rows"]))

    lists = {
        "销量榜": [(r["it"], r["page"], r["rank"], r["win"]) for r in res["sales"]["rows"]],
        "新品榜": [(r["it"], r["page"], r["rank"], r["win"]) for r in res["news"]["rows"]],
    }
    if include_hot:
        lists["热推榜"] = [(r["it"], r["page"], r["rank"], r["win"]) for r in res["hot"]["rows"]]
    pool = merge(lists, R)
    for rec in pool:
        rec["source_lists"] = sorted(set(s["list"] for s in rec["sources"]))

    inrange = [r for r in pool
               if isinstance(r.get("total_sold_count"), (int, float)) and r["total_sold_count"] >= 100]
    over5000 = [r for r in inrange if r["total_sold_count"] > 5000]
    recommend_full = (mode == "speed" and len(inrange) < args.target * 4)
    recommend_hot = (not include_hot and len(inrange) < args.target * 4)

    hot_meta = res["hot"]["meta"] if include_hot else {
        "name": "热推榜", "skipped": True, "reason": "not-run-default-fallback-only",
        "requested_page_limit": None, "pages_collected": 0, "item_count": 0,
        "stop_reason": "not-run-default-fallback-only", "windows": [],
    }
    payload = {
        "scan_metadata": {
            "region": R, "country": country, "category": args.category,
            "mode": mode, "mode_reason": reason, "target": args.target,
            "backend": "browser-skill(bsk)" if args.driver == "bsk" else "ego-browser",
            "sales": res["sales"]["meta"],
            "new_products": res["news"]["meta"],
            "hot": hot_meta,
            "hot_requested": include_hot,
            "deduplicated_count": len(pool),
            "default_sales_range_count": len(inrange),
            "over_5000_potential_count": len(over5000),
            "recommend_full": recommend_full,
            "recommend_hot": recommend_hot,
            "elapsed_sec": round(time.time() - t0, 1),
        },
        "items": pool,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)

    multi = sum(1 for r in pool if len(r["source_lists"]) > 1)
    pct("\n去重后 %d 个候选（多榜重叠 %d 个）| 总销量≥100 的潜在候选 %d 个（其中 >5000 需核验40%%例外 %d 个）" % (len(pool), multi, len(inrange), len(over5000)))
    if recommend_full:
        pct("提示：speed 模式区间内候选 %d 个，不足目标 %d×4，建议 --mode full 重跑" % (len(inrange), args.target))
    if recommend_hot:
        pct("提示：两榜区间内候选 %d 个，若筛查/详情后仍缺额，再加 --include-hot 补跑热推榜" % len(inrange))
    pct("saved: " + args.out)


if __name__ == "__main__":
    main()
