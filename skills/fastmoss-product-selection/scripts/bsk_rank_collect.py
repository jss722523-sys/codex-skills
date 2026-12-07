#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bsk 版榜单采集（销量榜 / 新品榜 / 热推榜）。

输出结构与 ego_collect.mjs 完全一致：{sales:{meta,rows}, news:{...}, hot:{...}, log:[...]}
rows 每项 {it, page, rank, win}；it 为 FastMoss 原始条目（product_id / title / cover /
total_sold_count / sold_count / launch_time / author_count / all_category_name / region）。

数据源（2026-12-07 实测，bsk 0.6.0）：
  销量榜  /api/goods/saleRank?page&pagesize=10&order=1,2&date_type=1&date_value=<日期>&region&l1_cid
  新品榜  /api/goods/newProduct?rank_type=11&page&order=1,2&pagesize=10&region&l1_cid&start_date&end_date
pagesize 上限 10（10 有效，20 起返回空数组），翻页必须逐页取；
多个 page 合并在一次页面内 fetch，减少 sync 次数。

筛选参数走 URL：站点 region（UK→GB）、一级类目 l1_cid。
l1_cid 取值来自页面「商品分类」单选（2026-12-07 核对），与界面标签一一对应。
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import time
from typing import Any, Callable

from bsk_driver import Bsk, BskError

BASE = "https://www.fastmoss.com/zh/e-commerce"
PAGE_SIZE = 10
HARD_CAP_PAGES = 120

# 站点：UI 用两位代码，接口也用两位代码（英国=GB）
REGION_CODE = {
    "UK": "GB", "GB": "GB", "US": "US", "ID": "ID", "VN": "VN", "TH": "TH",
    "MY": "MY", "PH": "PH", "ES": "ES", "MX": "MX", "DE": "DE", "FR": "FR",
    "IT": "IT", "BR": "BR", "JP": "JP", "SG": "SG", "AT": "AT", "BE": "BE",
    "NL": "NL", "PL": "PL", "PT": "PT",
}

# 一级类目 l1_cid（页面「商品分类」单选值，2026-12-07 实测）
CATEGORY_IDS = {
    "美妆个护": "14",
    "女装与女士内衣": "2",
    "保健": "25",
    "时尚配件": "8",
    "运动与户外": "9",
    "手机与数码": "16",
    "居家日用": "10",
    "食品饮料": "24",
    "汽车与摩托车": "23",
    "男装与男士内衣": "3",
    "收藏品": "30",
    "玩具和爱好": "19",
    "厨房用品": "11",
    "家装建材": "22",
    "电脑办公": "15",
    "箱包": "7",
    "鞋靴": "6",
    "宠物用品": "21",
    "家纺布艺": "12",
    "家电": "13",
    "个护用品": "17",
    "珠宝首饰": "28",
    "母婴用品": "18",
    "家具": "20",
    "儿童时尚": "4",
    "伊斯兰时尚": "5",
    "其他": "31",
}


def _yesterday(days_back: int = 1) -> str:
    return (_dt.date.today() - _dt.timedelta(days=days_back)).isoformat()


def _rank_path(page: int, region: str, l1: str, date_value: str) -> str:
    return ("/api/goods/saleRank?page=%d&pagesize=%d&order=1,2&date_type=1"
            "&date_value=%s&region=%s%s") % (
        page, PAGE_SIZE, date_value, region, ("&l1_cid=%s" % l1) if l1 else "")


def _new_path(page: int, region: str, l1: str, start: str, end: str) -> str:
    return ("/api/goods/newProduct?rank_type=11&page=%d&order=1,2&pagesize=%d"
            "&region=%s%s&start_date=%s&end_date=%s") % (
        page, PAGE_SIZE, region, ("&l1_cid=%s" % l1) if l1 else "", start, end)


def _items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    data = (payload or {}).get("data")
    if isinstance(data, dict):
        for key in ("rank_list", "list", "goods_list", "items"):
            if isinstance(data.get(key), list):
                return data[key]
        return []
    if isinstance(data, list):
        return data
    return []


def _total_count(payload: dict[str, Any]) -> "int | None":
    data = (payload or {}).get("data")
    if isinstance(data, dict):
        value = data.get("total_count")
        if isinstance(value, (int, float)):
            return int(value)
    return None


def _fetch_pages(bsk: Bsk, path_fn: Callable[[int], str], pages_limit: int,
                 stop_below: "float | None" = None, chunk: int = 5,
                 progress: "Callable[[str], None] | None" = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """按页取数；pages_limit=0 表示翻到分页结束（受 HARD_CAP_PAGES 约束）。"""
    rows: list[dict[str, Any]] = []
    page = 1
    pages_done = 0
    stop_reason = "hard-cap"
    total_pages: "int | None" = None

    while page <= HARD_CAP_PAGES:
        want = chunk
        if pages_limit:
            want = min(chunk, pages_limit - pages_done)
            if want <= 0:
                stop_reason = "page-limit"
                break
        paths = [path_fn(page + i) for i in range(want)]
        payloads = bsk.fetch_many(paths)
        empty = True
        for idx, payload in enumerate(payloads):
            items = _items(payload)
            if idx == 0:
                total_pages = _total_count(payload) or total_pages
            if not items:
                continue
            empty = False
            p = page + idx
            for rank, it in enumerate(items, start=1):
                rows.append({"it": it, "page": p, "rank": rank, "win": ""})
        pages_done += len(payloads)
        if empty:
            stop_reason = "empty-page"
            break
        if progress:
            progress("第 %d-%d 页已取，累计 %d 条" % (page, page + len(payloads) - 1, len(rows)))
        if stop_below is not None:
            last_page = [r for r in rows if r["page"] == page + len(payloads) - 1]
            nums = [r["it"].get("total_sold_count") for r in last_page
                    if isinstance(r["it"].get("total_sold_count"), (int, float))]
            if nums and max(nums) < stop_below:
                stop_reason = "page-below-threshold"
                break
        if total_pages and page + len(payloads) - 1 >= total_pages:
            stop_reason = "last-page"
            break
        page += len(payloads)
    else:
        stop_reason = "hard-cap"

    meta = {
        "pages_collected": pages_done,
        "item_count": len(rows),
        "stop_reason": stop_reason,
        "total_pages_reported": total_pages,
        "windows": [],
    }
    return rows, meta


def _tag_window(rows: list[dict[str, Any]], window: str) -> list[dict[str, Any]]:
    for row in rows:
        row["win"] = window
    return rows


def collect_list(bsk: Bsk, key: str, region: str, category: str,
                 pages: int, stop_below: "float | None" = None,
                 probe_dir: "str | None" = None) -> dict[str, Any]:
    l1 = CATEGORY_IDS.get(category)
    if not l1 and category:
        raise BskError("未知一级类目「%s」，可选：%s" % (category, "、".join(CATEGORY_IDS)), code="bad-category")

    if key == "sales":
        url = "%s/saleslist?region=%s%s" % (BASE, region, ("&l1_cid=%s" % l1) if l1 else "")
        date_value = _yesterday(1)
        rows, meta = _fetch_pages(bsk, lambda p: _rank_path(p, region, l1, date_value or ""),
                                  pages, stop_below)
        meta["name"] = "销量榜"
        meta["api"] = "saleRank"
        meta["windows"] = [date_value]
    elif key == "news":
        url = "%s/newProducts?region=%s%s" % (BASE, region, ("&l1_cid=%s" % l1) if l1 else "")
        start = end = _yesterday(2)
        rows, meta = _fetch_pages(bsk, lambda p: _new_path(p, region, l1, start, end),
                                  pages, stop_below)
        if not rows:
            for back in (1, 3, 5, 7):
                start = end = _yesterday(back)
                rows, meta = _fetch_pages(bsk, lambda p: _new_path(p, region, l1, start, end),
                                          pages, stop_below)
                if rows:
                    break
        meta["name"] = "新品榜"
        meta["api"] = "newProduct"
        meta["windows"] = [start]
    elif key == "hot":
        raise BskError("热推榜接口尚未标定（默认不跑）；需要时用页面兜底或补标定", code="hot-not-calibrated")
    else:
        raise BskError("未知榜单 %s" % key, code="bad-list")

    if not rows:
        bsk.navigate(url)
        raise BskError("%s 未取到数据（可能未登录/游客态/接口变更）：%s" % (meta.get("name"), url),
                       code="empty-list")
    _tag_window(rows, (meta.get("windows") or [""])[0])
    meta["filters"] = {"region": region, "l1_cid": l1, "url": url}
    meta["item_count"] = len(rows)
    if probe_dir:
        os.makedirs(probe_dir, exist_ok=True)
        with open(os.path.join(probe_dir, "meta-%s.json" % key), "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False, indent=1)
    return {"meta": meta, "rows": rows}


def collect(cfg: dict[str, Any], bsk: Bsk, probe_dir: "str | None" = None) -> dict[str, Any]:
    region = REGION_CODE.get(str(cfg.get("region") or "").upper())
    if not region:
        raise BskError("未知站点 region=%s" % cfg.get("region"), code="bad-region")
    category = cfg.get("category") or ""
    sales_pages = int(cfg.get("salesPages") or 0)
    new_pages = int(cfg.get("newPages") or 0)
    new_stop = cfg.get("newStopBelow")
    include_hot = bool(cfg.get("includeHot"))

    # 在 FastMoss 域内建立会话页面，后续接口都在页面内 fetch
    bsk.navigate("%s/saleslist?region=%s" % (BASE, region))
    log: "list[dict[str, Any]]" = []

    t0 = time.time()
    sales = collect_list(bsk, "sales", region, category, sales_pages, None, probe_dir)
    log.append({"list": "销量榜", "pages": sales["meta"]["pages_collected"],
                "rows": len(sales["rows"]), "stop": sales["meta"]["stop_reason"]})

    news = collect_list(bsk, "news", region, category, new_pages,
                        float(new_stop) if new_stop is not None else None, probe_dir)
    log.append({"list": "新品榜", "pages": news["meta"]["pages_collected"],
                "rows": len(news["rows"]), "stop": news["meta"]["stop_reason"]})

    if include_hot:
        hot = {"meta": {"name": "热推榜", "skipped": True, "reason": "hot-not-calibrated",
                        "pages_collected": 0, "item_count": 0, "windows": []},
               "rows": []}
    else:
        hot = {"meta": {"name": "热推榜", "skipped": True, "reason": "not-run-default-fallback-only",
                        "pages_collected": 0, "item_count": 0, "windows": []},
               "rows": []}
    log.append({"list": "热推榜", "pages": 0, "rows": 0,
                "stop": hot["meta"].get("reason")})

    for entry in (sales, news, hot):
        try:
            entry["meta"]["elapsed_sec"] = round(time.time() - t0, 1)
        except Exception:
            pass
    return {"sales": sales, "news": news, "hot": hot, "log": log}
