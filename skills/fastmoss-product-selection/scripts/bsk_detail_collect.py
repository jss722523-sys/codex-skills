#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bsk 版详情核验：逐品取评分、评论数、商品卡占比、近 7 天日销量、必要时近 30 天销量。

实现方式（bsk 0.6.x）：
ego 版靠 CDP 早期注入抓 `/api/goods/v3/overview?d_type=7` 的响应体；bsk 0.6 的
`network` 不返回响应体，因此改成在 FastMoss 页面内用 fetch 直接取同源接口：

  /api/goods/v3/baseInfo?product_id=<id>            → 评分 / 评论数 / 上架时间 / 标题
  /api/goods/v3/overview?product_id=<id>&d_type=7   → 7 天逐日销量 + 商品卡占比
  /api/goods/v3/overview?product_id=<id>&d_type=30  → 仅当 7 天销量 > 5000 时补 30 天

输出字段与 ego 版一致（product_id / rating / reviews / title / days / card_share /
total_units / thirty_day_units / error / elapsed_ms），th_merge / th_judge 可直接消费。
"""
from __future__ import annotations

import time
from typing import Any

from bsk_driver import Bsk, BskError

FASTMOSS_HOME = "https://www.fastmoss.com/zh/e-commerce/search?region=GB"


def _parse_share(value: Any) -> "float | None":
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) / 100 if value > 1 else float(value)
    text = str(value).replace("%", "").strip()
    try:
        return float(text) / 100
    except ValueError:
        return None


def _from_payloads(base: dict[str, Any], ov: dict[str, Any], ov30: dict[str, Any]) -> dict[str, Any]:
    prod = (base.get("data") or {}).get("product") or {}
    data = ov.get("data") or {}
    overview = data.get("overview") or {}
    chart = data.get("chart_list") or []
    channels = ((data.get("channel_distribution") or {}).get("units_sold") or {}).get("list") or []
    card = None
    for item in channels:
        if "product_card" in str(item.get("source") or ""):
            card = item
            break
    days = [{"date": str(x.get("dt") or x.get("date_str") or ""),
             "units": int(x.get("inc_sold_count") or 0)} for x in chart]
    rec: dict[str, Any] = {
        "rating": prod.get("product_rating"),
        "reviews": prod.get("review_count"),
        "title": prod.get("title"),
        "launch_time": prod.get("launch_time"),
        "days": days,
        "card_share": _parse_share((card or {}).get("propotion")),
        "card_units": (card or {}).get("sold_count"),
        "total_units": overview.get("sold_count"),
        "author_count": overview.get("author_count"),
        "aweme_count": overview.get("aweme_count"),
        "live_count": overview.get("live_count"),
        "window_units": overview.get("sold_count"),
    }
    if ov30:
        d30 = ov30.get("data") or {}
        units30 = (d30.get("overview") or {}).get("sold_count")
        if units30 is not None:
            rec["thirty_day_units"] = int(units30)
    if not days:
        rec["error"] = "empty-overview"
    return rec


def collect(ids: "list[str]", bsk: Bsk, progress: bool = True, batch: int = 5) -> "list[dict[str, Any]]":
    """批量核验。每 batch 个品只做一次 sync（fetch 在页面内并发/顺序执行）。"""
    url = bsk.current_url()
    if "fastmoss.com" not in url:
        bsk.navigate(FASTMOSS_HOME)

    out: "list[dict[str, Any]]" = []
    t0 = time.time()
    for start in range(0, len(ids), batch):
        chunk = [str(x) for x in ids[start:start + batch]]
        paths: "list[str]" = []
        for pid in chunk:
            paths.append("/api/goods/v3/baseInfo?product_id=%s" % pid)
            paths.append("/api/goods/v3/overview?product_id=%s&d_type=7" % pid)
        t_item = time.time()
        payloads = bsk.fetch_many(paths)
        for i, pid in enumerate(chunk):
            base = payloads[2 * i] if 2 * i < len(payloads) else {}
            ov = payloads[2 * i + 1] if 2 * i + 1 < len(payloads) else {}
            rec = _from_payloads(base, ov, {})
            rec["product_id"] = pid
            out.append(rec)

        # 7 天 > 5000 才补 30 天，避免无谓请求
        need30 = [r for r in out[-len(chunk):]
                  if isinstance(r.get("total_units"), (int, float)) and r["total_units"] > 5000]
        if need30:
            p30 = bsk.fetch_many(["/api/goods/v3/overview?product_id=%s&d_type=30" % r["product_id"]
                                  for r in need30])
            for rec, payload in zip(need30, p30):
                d30 = (payload.get("data") or {})
                units30 = (d30.get("overview") or {}).get("sold_count")
                if units30 is not None:
                    rec["thirty_day_units"] = int(units30)

        per = int((time.time() - t_item) * 1000 / max(1, len(chunk)))
        for rec in out[-len(chunk):]:
            rec["elapsed_ms"] = per
        if progress:
            ok = sum(1 for r in out if r.get("days"))
            print("  已核验 %d/%d（有 7 天序列 %d，累计 %.0fs）" % (len(out), len(ids), ok, time.time() - t0), flush=True)

    return out


def collect_one(pid: str, bsk: Bsk) -> dict[str, Any]:
    return collect([pid], bsk, progress=False)[0]
