#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""候选采集（默认顺序）：商品销量榜 -> 新品榜 -> 按商品 ID 去重 -> 输出。

对应 SKILL.md 3.1：
  1. 销量榜取已形成销量的候选
  2. 新品榜补充近期上架、正在起量的候选
  3. 按商品 ID 去重；各榜排名与统计窗口分别保留，销量不合并
  4. 后续由 screen_listing_signals.py 做赠品筛查，再进详情核验
  5. 热推榜默认不跑；两榜经筛查后仍缺目标数量时，显式加 --include-hot

**关键：URL 里的 region 只是预选，必须真实点击「国家/地区」再点「商品分类」，
并核对「已选条件」与表格行数；否则会拿到空表还以为该站点没数据。**

模式按目标出数自动定（也可 --mode 强制）：
  target >= 15  -> full  ：销量榜和新品榜翻到分页结束
  target <  15  -> speed ：销量榜 10 页、新品榜整页<100 即停
热推榜默认关闭；缺额补充时用 --include-hot，未指定页数则最多 3 页。
speed 跑完若区间内候选不足 target*4，脚本会提示建议改跑 full（不静默切换模式）。

用法：
  python collect_candidates.py --session <sid> --region UK [--country 英国] [--category 时尚配件]
                               [--target 20] [--mode auto|speed|full] [--include-hot] [--out pool.json]

输出 JSON：{scan_metadata, items}；每项含 id / title / total_sold_count /
sources[{list,page,rank,window,sold_count,total_sold_count}]。
"""
import argparse
import json
import os
import subprocess
import sys
import time

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BSK = os.environ.get("BSK_BIN") or "bsk"

REGION_LABEL = {
    "US": "美国", "UK": "英国", "GB": "英国", "DE": "德国", "ES": "西班牙",
    "FR": "法国", "IT": "意大利", "NL": "荷兰", "BE": "比利时", "PL": "波兰",
    "PT": "葡萄牙", "AT": "奥地利", "VN": "越南", "TH": "泰国", "MY": "马来西亚",
    "PH": "菲律宾", "ID": "印度尼西亚", "SG": "新加坡", "MX": "墨西哥",
    "BR": "巴西", "JP": "日本",
}


def run(args, timeout=120):
    try:
        p = subprocess.run(
            [BSK] + args + ["--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"_error": "timeout", "_raw": ""}
    except Exception as exc:
        return {"_error": type(exc).__name__, "_raw": str(exc)[:200]}
    try:
        return json.loads(p.stdout.strip())
    except Exception:
        return {"_error": "json_parse", "_raw": (p.stdout or "")[:200]}


def ev(session, js, timeout=90):
    r = run(["evaluate", "--session", session, js], timeout=timeout)
    return r.get("value", r.get("_raw", ""))


INJECT = r"""
(function(){
  window.__cap = [];
  var grab = function(u, b){
    if (u.indexOf('/api/goods/') >= 0 && (u.indexOf('saleRank') >= 0 || u.indexOf('newProduct') >= 0 || u.indexOf('popRank') >= 0)) {
      window.__cap.push({url: u, body: (b || '').slice(0, 600000)});
    }
  };
  var of = window.fetch;
  window.fetch = function(){
    var a = arguments;
    var u = (typeof a[0] === 'string') ? a[0] : (a[0] && a[0].url) || '';
    return of.apply(this, a).then(function(r){
      try { var c = r.clone(); c.text().then(function(t){ grab(u, t); }).catch(function(){}); } catch(e){}
      return r;
    });
  };
  var oo = XMLHttpRequest.prototype.open, os = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(m, u){ this.__u = u; return oo.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function(){
    var x = this;
    x.addEventListener('load', function(){ try { grab(x.__u || '', x.responseText); } catch(e){} });
    return os.apply(this, arguments);
  };
  return 'INJECTED';
})()
"""

# 在「国家/地区」那一行的容器里找按钮，避免点到页面别处的同名文字
CLICK_IN_GROUP = r"""
(function(){
  var groupLabel = '%s';
  var want = '%s';
  var labels = Array.from(document.querySelectorAll('*')).filter(function(e){
    return e.children.length === 0 && e.offsetParent && String(e.textContent).trim() === groupLabel;
  });
  if (!labels.length) return 'NO-LABEL';
  var box = labels[0].closest('div');
  for (var up = 0; up < 5 && box; up++) {
    var hit = Array.from(box.querySelectorAll('.ant-radio-button-wrapper, label, span, div'))
      .filter(function(e){ return String(e.textContent).trim() === want; });
    if (hit.length) { hit[0].click(); return 'CLICKED'; }
    box = box.parentElement;
  }
  return 'NO-BUTTON:' + want;
})()
"""

STATE = r"""
(function(){
  var t = (document.querySelector('main') || document.body).innerText.replace(/\s+/g, ' ');
  var rows = document.querySelectorAll('main table tbody tr').length;
  var picked = (t.split('已选条件')[1] || '').slice(0, 100);
  var first = rows ? String(document.querySelectorAll('main table tbody tr')[0].innerText).replace(/\s+/g,' ').slice(0, 60) : '';
  return JSON.stringify({rows: rows, picked: picked, first: first});
})()
"""

COUNT = "(function(){ return (window.__cap || []).length; })()"

LAST = r"""
(function(){
  var c = window.__cap || [];
  if (!c.length) return 'EMPTY';
  var x = c[c.length - 1];
  return x.url + '\n@@BODY@@\n' + x.body;
})()
"""

NEXT = r"""
(function(){
  var btn = document.querySelector('.ant-pagination-next');
  if (!btn) return 'NO-NEXT';
  if (String(btn.className).indexOf('disabled') >= 0) return 'DISABLED';
  (btn.querySelector('button') || btn).click();
  return 'CLICKED';
})()
"""


def window_of(url):
    """从请求 URL 还原统计窗口，用于保留各自口径。

    热推榜与销量榜都用 date_type，但属于不同榜单、不同口径，窗口前缀带「热推」区分，
    避免后续把两榜销量当成同一窗口合并。
    """
    prefix = ""
    if "newProduct" in url:
        # 新品榜页面列名是「三日销量」，不是当日销量；窗口写清楚避免被当单日口径
        base = "上架日·三日销量"
    else:
        if "date_type=1" in url:
            base = "日"
        elif "date_type=2" in url:
            base = "周"
        elif "date_type=3" in url:
            base = "月"
        else:
            base = "窗口未知"
        if "popRank" in url:
            prefix = "热推"
    parts = []
    for key in ("date_value", "start_date", "end_date"):
        for seg in url.split("&"):
            if seg.startswith(key + "="):
                parts.append(seg.split("=", 1)[1])
    return prefix + base + (":" + "/".join(parts) if parts else "")


def read_state(session):
    raw = ev(session, STATE)
    try:
        return json.loads(raw)
    except Exception:
        return {"rows": 0, "picked": "", "first": ""}


def wait_state(session, want_country=None, want_category=None, need_rows=2, budget=45):
    """轮询到条件满足或超时，避免固定 sleep 读早了把有数据当没数据。"""
    end = time.time() + budget
    st = {"rows": 0, "picked": "", "first": ""}
    while time.time() < end:
        st = read_state(session)
        ok_c = (want_country is None) or (want_country in st["picked"])
        ok_g = (want_category is None) or (want_category in st["picked"])
        if ok_c and ok_g and st["rows"] >= need_rows:
            return st
        time.sleep(0.6)
    return st


def apply_filters(session, name, category, country):
    """点国家 -> 点类目 -> 核对；不生效就再来一轮。"""
    st_c = ev(session, CLICK_IN_GROUP % ("国家/地区", country))
    st_g = ev(session, CLICK_IN_GROUP % ("商品分类", category))
    state = wait_state(session, country, category, 2, 45)
    print("  [%s] 点国家=%s 点类目=%s | 已选=%s | 行数=%s" % (
        name, st_c, st_g, state["picked"][:70], state["rows"]))

    if state["rows"] <= 1 or country not in state["picked"] or category not in state["picked"]:
        # 再补一轮：先回全部类目，重新点国家，再点类目
        ev(session, CLICK_IN_GROUP % ("商品分类", "全部"))
        time.sleep(1.2)
        ev(session, CLICK_IN_GROUP % ("国家/地区", country))
        ev(session, CLICK_IN_GROUP % ("商品分类", category))
        state = wait_state(session, country, category, 2, 40)
        print("  [%s] 重试后 | 已选=%s | 行数=%s" % (name, state["picked"][:70], state["rows"]))
    return state


def collect(session, name, url, pages, category, country, stop_below=None):
    out = []
    meta = {
        "name": name,
        "requested_page_limit": pages,
        "pages_collected": 0,
        "item_count": 0,
        "stop_reason": None,
        "windows": [],
    }
    r = run(["navigate", url, "--session", session])
    if r.get("exit_code"):
        print("  [%s] 导航失败: %s" % (name, str(r.get("message"))[:60]))
        meta["stop_reason"] = "navigation-failed"
        return out, meta
    ev(session, INJECT)
    wait_state(session, None, None, 2, 40)
    state = apply_filters(session, name, category, country)
    if country not in state["picked"]:
        print("  [%s] 警告：国家未生效" % name)
    if state["rows"] <= 1:
        print("  [%s] 该组合无数据行" % name)
        meta["stop_reason"] = "no-data-rows"
        return out, meta

    seen_urls = set()
    total_items = 0
    page = 1
    hard_cap = 400
    while page <= hard_cap:
        if pages > 0 and page > pages:
            meta["stop_reason"] = "page-limit"
            break
        raw = ev(session, LAST)
        if not raw or raw == "EMPTY" or "@@BODY@@" not in raw:
            print("  [%s] 第 %d 页无接口返回，停" % (name, page))
            meta["stop_reason"] = "no-api-response"
            break
        u, body = raw.split("@@BODY@@", 1)
        if u in seen_urls:
            print("  [%s] 第 %d 页 URL 未变，停" % (name, page))
            meta["stop_reason"] = "page-url-unchanged"
            break
        seen_urls.add(u)
        try:
            j = json.loads(body)
            d = j.get("data") or {}
            lst = d.get("rank_list") or d.get("list") or []
        except Exception:
            lst = []
            print("  [%s] 第 %d 页解析失败" % (name, page))
        win = window_of(u)
        if win not in meta["windows"]:
            meta["windows"].append(win)
        total_items += len(lst)
        meta["pages_collected"] = page
        print("  [%s] 第 %d 页 %d 条（累计 %d）| %s" % (name, page, len(lst), total_items, win))
        for idx, it in enumerate(lst, 1):
            out.append((it, page, idx, win))
        if stop_below is not None and lst:
            totals = [it.get("total_sold_count") for it in lst]
            numeric = [float(v) for v in totals if isinstance(v, (int, float))]
            if numeric and len(numeric) == len(totals) and max(numeric) < stop_below:
                print("  [%s] 第 %d 页全部低于总销量 %s，停止（%s）" % (name, page, stop_below, win))
                meta["stop_reason"] = "page-total-sales-below-%g" % stop_below
                break
        if not lst:
            meta["stop_reason"] = meta["stop_reason"] or "empty-page"
            break
        st = ev(session, NEXT)
        if st != "CLICKED":
            print("  [%s] 翻页结束（%s），共 %d 页 / %d 条" % (name, st, page, total_items))
            meta["stop_reason"] = "pagination-%s" % str(st).lower().replace("_", "-")
            break
        before = ev(session, COUNT)
        end = time.time() + 12
        while time.time() < end:
            if ev(session, COUNT) != before:
                break
            time.sleep(0.4)
        page += 1
    meta["item_count"] = len(out)
    if meta["stop_reason"] is None:
        meta["stop_reason"] = "hard-cap" if page > hard_cap else "unknown"
    return out, meta


def merge(rows_by_list, region):
    pool = {}
    for list_name, rows in rows_by_list.items():
        for it, page, rank, win in rows:
            pid = str(it.get("product_id"))
            rec = pool.get(pid)
            if not rec:
                rec = {
                    "id": pid,
                    "title": it.get("title"),
                    "cover": it.get("cover"),
                    "total_sold_count": it.get("total_sold_count"),
                    "launch_time": it.get("launch_time"),
                    "author_count": it.get("author_count"),
                    "categories": it.get("all_category_name"),
                    "region": it.get("region") or region,
                    "sources": [],
                }
                pool[pid] = rec
            if rec.get("total_sold_count") is None and it.get("total_sold_count") is not None:
                rec["total_sold_count"] = it.get("total_sold_count")
            if not rec.get("title") and it.get("title"):
                rec["title"] = it.get("title")
            rec["sources"].append({
                "list": list_name,
                "page": page,
                "rank_in_list": (page - 1) * 10 + rank,
                "window": win,
                "sold_count": it.get("sold_count"),
                "total_sold_count": it.get("total_sold_count"),
            })
    return list(pool.values())


MODE_PRESETS = {
    # speed：小批量出数用，榜单只取前列；热推榜默认不跑
    "speed": {"sales_pages": 10, "new_stop_below": 100.0},
    # full：20 品以上用，销量榜和新品榜翻到分页结束；热推榜仍默认不跑
    "full": {"sales_pages": 0, "new_stop_below": 0.0},
}
TARGET_FULL_THRESHOLD = 15


def resolve_mode(args):
    """目标出数 >=15 用 full，<15 用 speed；--mode 可强制；单项参数可覆盖预设。"""
    if args.mode in MODE_PRESETS:
        mode, reason = args.mode, "命令行强制 %s" % args.mode
    elif args.target >= TARGET_FULL_THRESHOLD:
        mode = "full"
        reason = "目标 %d 品 >= %d，按规则用 full" % (args.target, TARGET_FULL_THRESHOLD)
    else:
        mode = "speed"
        reason = "目标 %d 品 < %d，按规则用 speed" % (args.target, TARGET_FULL_THRESHOLD)
    p = dict(MODE_PRESETS[mode])
    if args.sales_pages is not None:
        p["sales_pages"] = args.sales_pages
        reason += "；销量榜页数手动指定 %s" % args.sales_pages
    if args.new_stop_below is not None:
        p["new_stop_below"] = args.new_stop_below
    return mode, reason, p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True)
    ap.add_argument("--region", required=True)
    ap.add_argument("--country", default="", help="界面国家/地区按钮文字，默认按 region 推断")
    ap.add_argument("--category", default="时尚配件")
    ap.add_argument("--target", type=int, default=20, help="目标出数（决定默认模式）：>=15 用 full，<15 用 speed")
    ap.add_argument("--mode", default="auto", choices=["auto", "speed", "full"], help="auto 按 target 推断")
    ap.add_argument("--sales-pages", type=int, default=None, help="覆盖预设；0=全部页")
    ap.add_argument("--new-pages", type=int, default=0, help="0=全部页")
    ap.add_argument("--new-stop-below", type=float, default=None, help="新品榜整页总销量均低于该值时停止；0=关闭")
    ap.add_argument("--include-hot", action="store_true", help="两榜经筛查仍缺目标数量时补跑热推榜")
    ap.add_argument("--hot-pages", type=int, default=None, help="热推榜页数；指定即自动开启，0=全部页")
    ap.add_argument("--out", default="candidates_pool.json")
    args = ap.parse_args()

    R = args.region.upper()
    country = args.country or REGION_LABEL.get(R, "")
    if not country:
        print("缺少国家按钮文字，请用 --country 指定（如 英国）")
        sys.exit(2)

    mode, mode_reason, preset = resolve_mode(args)
    sales_pages = preset["sales_pages"]
    new_stop = preset["new_stop_below"] if preset["new_stop_below"] > 0 else None
    include_hot = args.include_hot or args.hot_pages is not None
    hot_pages = args.hot_pages if args.hot_pages is not None else (3 if include_hot else None)
    print("站点 %s（界面按钮：%s）| 类目 %s" % (R, country, args.category))
    print("模式 %s（%s）| 销量榜 %s 页 / 新品榜 stop_below %s / 热推榜 %s" % (
        mode, mode_reason,
        "全部" if sales_pages == 0 else sales_pages,
        new_stop if new_stop is not None else "关闭",
        (("全部页" if hot_pages == 0 else "%s 页" % hot_pages) if include_hot else "不跑（默认）")))

    print("① 销量榜")
    sales, sales_meta = collect(args.session, "销量榜",
                                "https://www.fastmoss.com/zh/e-commerce/saleslist",
                                sales_pages, args.category, country, None)
    print("② 新品榜")
    newp, new_meta = collect(args.session, "新品榜",
                             "https://www.fastmoss.com/zh/e-commerce/newProducts",
                             args.new_pages, args.category, country, new_stop)
    if include_hot:
        print("③ 热推榜（显式补跑，默认最多 3 页）")
        hot, hot_meta = collect(args.session, "热推榜",
                                "https://www.fastmoss.com/zh/e-commerce/hotlist",
                                hot_pages, args.category, country, None)
    else:
        hot = []
        hot_meta = {
            "name": "热推榜",
            "skipped": True,
            "reason": "not-run-default-fallback-only",
            "requested_page_limit": None,
            "pages_collected": 0,
            "item_count": 0,
            "stop_reason": "not-run-default-fallback-only",
            "windows": [],
        }

    rows_by_list = {"销量榜": sales, "新品榜": newp}
    if include_hot:
        rows_by_list["热推榜"] = hot
    pool = merge(rows_by_list, R)
    for r in pool:
        r["source_lists"] = sorted(set(s["list"] for s in r["sources"]))

    inrange = [r for r in pool if isinstance(r.get("total_sold_count"), (int, float)) and r["total_sold_count"] >= 100]
    over5000 = [r for r in inrange if r["total_sold_count"] > 5000]
    recommend_full = (mode == "speed" and len(inrange) < args.target * 4)
    recommend_hot = (not include_hot and len(inrange) < args.target * 4)
    payload = {
        "scan_metadata": {
            "region": R,
            "country": country,
            "category": args.category,
            "mode": mode,
            "mode_reason": mode_reason,
            "target": args.target,
            "sales": sales_meta,
            "new_products": new_meta,
            "hot": hot_meta,
            "hot_requested": include_hot,
            "deduplicated_count": len(pool),
            "default_sales_range_count": len(inrange),
            "over_5000_potential_count": len(over5000),
            "recommend_full": recommend_full,
            "recommend_hot": recommend_hot,
        },
        "items": pool,
    }
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)
    multi = sum(1 for r in pool if len(r["source_lists"]) > 1)
    print("\n去重后 %d 个候选（多榜重叠 %d 个）| 总销量≥100 的潜在候选 %d 个（其中 >5000 需核验40%%例外 %d 个）" % (len(pool), multi, len(inrange), len(over5000)))
    if recommend_full:
        print("提示：speed 模式区间内候选 %d 个，不足目标 %d×4，建议 --mode full 重跑" % (len(inrange), args.target))
    if recommend_hot:
        print("提示：两榜区间内候选 %d 个，可能不足目标 %d×4；完成赠品筛查/详情后若仍缺额，再加 --include-hot 补跑热推榜" % (len(inrange), args.target))
    print("saved:", args.out)


if __name__ == "__main__":
    main()
