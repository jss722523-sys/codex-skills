#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministically classify FastMoss detail records and select a mixed shortlist."""
import argparse
import json
import math
import re
import statistics
import sys
from difflib import SequenceMatcher
from pathlib import Path

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and math.isfinite(value):
        return float(value)
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        try:
            return float(text)
        except ValueError:
            return None
    return None


def normalized_title(title):
    return re.sub(r"[^\w]+", "", str(title or "").casefold(), flags=re.UNICODE)


def first_number(item, *keys):
    for key in keys:
        value = number(item.get(key))
        if value is not None:
            return value
    return None


NEW_PRODUCT_HINTS = ("新品", "newproduct", "new_product", "new-list", "new_list")
SALE_LIST_HINTS = ("销量", "salerank", "sale_rank", "bestseller", "热推", "hot")


def source_mode(item):
    """按 source_lists / source_list 判定候选来源榜。

    返回 "sale"（销量榜 / 热推榜，走 7 天主规则）、"new"（新品榜，走 3 天专项规则）或 None。
    同一商品同时出现于销量榜与新品榜时按销量榜处理（规则更严）。
    """
    srcs = []
    for key in ("source_lists", "sources", "source_list"):
        value = item.get(key)
        if isinstance(value, str):
            srcs.append(value)
        elif isinstance(value, list):
            for entry in value:
                if isinstance(entry, str):
                    srcs.append(entry)
                elif isinstance(entry, dict):
                    for sub in ("list", "list_title", "name", "type"):
                        if entry.get(sub):
                            srcs.append(str(entry[sub]))
        elif isinstance(value, dict):
            for sub in ("list", "list_title", "name", "type"):
                if value.get(sub):
                    srcs.append(str(value[sub]))
    text = " ".join(str(s).lower() for s in srcs)
    if any(k in text for k in SALE_LIST_HINTS):
        return "sale"
    if any(k in text for k in NEW_PRODUCT_HINTS):
        return "new"
    return None


def classify(item, sales_min, sales_max, rating_min, card_min, fallback_ratio, sales_over_ratio_min,
             rank_mode="auto", new_tail_ratio=0.90):
    """rank_mode: auto（按来源榜自动分流）/ sale（7 天主规则）/ new（新品榜 3 天专项规则）。

    新品榜分流依据 SKILL 6.5：新品上架前天数必然为 0，「7 天每天有销量」在数学上不可满足，
    因此新品榜只判 ①评分≥4.5 ②近 3 天增长或平稳（三天均有销量、末点 ≥ 首点×90%）③商品卡>40%；
    总销量区间与评论门槛不适用，只记录不作否决。
    """
    mode = rank_mode if rank_mode in ("sale", "new") else (source_mode(item) or "sale")
    # 总销量口径：优先用全量总销量（榜单 total_sold_count）；
    # total_units 是详情接口按窗口（d_type=7）返回的期间销量，不能当总销量用。
    total = number(item.get("total_sold_count"))
    if total is None:
        total = number(item.get("total_units"))
    rating = number(item.get("rating"))
    share = number(item.get("card_share"))
    if share is not None and share > 1:
        share /= 100

    observations = item.get("days") or []
    day_rows = []
    for row in observations:
        units = number(row.get("units"))
        if row.get("date") and units is not None:
            day_rows.append((str(row["date"]), int(units)))
    if mode == "new":
        day_rows = sorted(dict(day_rows).items())[:3]
    else:
        day_rows = sorted(dict(day_rows).items())[-7:]
    days = [units for _, units in day_rows]

    failures = []
    thirty_day_units = first_number(item, "thirty_day_units", "last30_units", "units_30d", "sold_count_30d")
    if mode == "new":
        trend_ratio = None
        trend_label = None
        if rating is None or rating < rating_min:
            failures.append(f"新品榜：评分低于{rating_min:g}或缺失")
        if share is None or share <= card_min:
            failures.append(f"新品榜：商品卡销量占比不高于{card_min * 100:g}%或缺失")
        if len(days) < 3:
            failures.append("新品榜：近3天日销量不完整")
        else:
            if any(v <= 0 for v in days):
                failures.append("新品榜：近3天有零销量日")
            if days[0] > 0:
                trend_ratio = round(days[-1] / days[0], 6)
                if days[-1] < days[0] * new_tail_ratio:
                    failures.append(
                        f"新品榜：近3天末点低于首点的{new_tail_ratio * 100:g}%（非增长或平稳）"
                    )
                trend_label = "增长" if trend_ratio > 1 else (
                    "平稳" if trend_ratio >= new_tail_ratio else "下降")
        return {
            "product_id": str(item.get("product_id") or item.get("id") or ""),
            "title": item.get("title") or "",
            "cover": item.get("cover"),
            "rating": rating,
            "total_units": int(total) if total is not None else None,
            "thirty_day_units": int(thirty_day_units) if thirty_day_units is not None else None,
            "thirty_day_share": round(thirty_day_units / total, 6) if total and thirty_day_units is not None else None,
            "card_share": share,
            "days": days,
            "day_dates": [date for date, _ in day_rows],
            "window_days": len(days),
            "window_label": "新品3日" if len(days) == 3 else f"新品{len(days)}日",
            "seven_day_units": sum(days) if days else None,
            "first3_avg": round(sum(days) / len(days), 1) if days else None,
            "last3_avg": round(days[-1], 1) if days else None,
            "trend_ratio": trend_ratio,
            "trend_label": trend_label,
            "rule_mode": "new3d",
            "status": "正式通过" if not failures else "观察",
            "failure_reasons": failures,
            "launch_time": item.get("launch_dom") or item.get("launch_time"),
            "author_count": item.get("author_count"),
            "source_lists": item.get("source_lists") or [],
        }
    sales_ok = total is not None and total >= sales_min and total <= sales_max
    if total is not None and total > sales_max:
        sales_ok = (
            thirty_day_units is not None
            and total > 0
            and thirty_day_units / total >= sales_over_ratio_min
        )
    if not sales_ok:
        failures.append(f"总销量不在{sales_min:g}-{sales_max:g}")
        if total is not None and total > sales_max:
            if thirty_day_units is None:
                failures.append("超过总销量上限但缺少近30天销量")
            elif total > 0:
                failures.append(
                    f"近30天销量占比{thirty_day_units / total * 100:.1f}%未达到{sales_over_ratio_min * 100:g}%"
                )
    if rating is None or rating < rating_min:
        failures.append(f"评分低于{rating_min:g}或缺失")
    if share is None or share <= card_min:
        failures.append(f"商品卡销量占比不高于{card_min * 100:g}%或缺失")
    first3 = None
    last3 = None
    trend_ratio = None
    trend_label = None
    if len(days) < 7:
        failures.append("近7天日销量不完整")
    else:
        zero_days = [v for v in days if v <= 0]
        if zero_days:
            failures.append(f"近7天有{len(zero_days)}天零销量")
        first3 = sum(days[:3]) / 3
        last3 = sum(days[-3:]) / 3
        if last3 < first3 * fallback_ratio:
            failures.append(f"后3日均值低于前3日均值的{fallback_ratio * 100:g}%")
        if first3 > 0:
            trend_ratio = round(last3 / first3, 6)
            trend_label = "增长" if trend_ratio > 1 else ("平稳" if trend_ratio >= fallback_ratio else "下降")
        nonzero = [v for v in days if v > 0]
        if nonzero:
            median = statistics.median(nonzero)
            for i, value in enumerate(days[:-1]):
                if median > 0 and value >= 3 * median and days[i + 1] == 0:
                    failures.append("单日冲高后归零")
                    break
            signs = [1 if days[i + 1] > days[i] else -1 for i in range(6) if days[i + 1] != days[i]]
            reversals = sum(signs[i] != signs[i - 1] for i in range(1, len(signs)))
            if reversals >= 4 and max(nonzero) >= 3 * min(nonzero):
                failures.append("明显过山车走势")

    return {
        "product_id": str(item.get("product_id") or item.get("id") or ""),
        "title": item.get("title") or "",
        "cover": item.get("cover"),
        "rating": rating,
        "total_units": int(total) if total is not None else None,
        "thirty_day_units": int(thirty_day_units) if thirty_day_units is not None else None,
        "thirty_day_share": round(thirty_day_units / total, 6) if total and thirty_day_units is not None else None,
        "card_share": share,
        "days": days,
        "day_dates": [date for date, _ in day_rows],
        "window_days": len(days),
        "window_label": "近7天",
        "seven_day_units": sum(days) if days else None,
        "first3_avg": round(sum(days[:3]) / 3, 1) if len(days) >= 3 else None,
        "last3_avg": round(sum(days[-3:]) / 3, 1) if len(days) >= 3 else None,
        "trend_ratio": trend_ratio,
        "trend_label": trend_label,
        "rule_mode": "sale7d",
        "status": "正式通过" if not failures else "观察",
        "failure_reasons": failures,
        "launch_time": item.get("launch_dom") or item.get("launch_time"),
        "author_count": item.get("author_count"),
        "source_lists": item.get("source_lists") or [],
    }


def mark_near_duplicates(rows, threshold):
    for i, row in enumerate(rows):
        row["near_duplicate_of"] = None
        row["near_duplicate_reason"] = ""
        for prior in rows[:i]:
            if row["product_id"] == prior["product_id"]:
                continue
            title = normalized_title(row.get("title"))
            prior_title = normalized_title(prior.get("title"))
            same_cover = bool(row.get("cover") and row.get("cover") == prior.get("cover"))
            ratio = SequenceMatcher(None, title, prior_title).ratio() if title and prior_title else 0.0
            if same_cover or (title and prior_title and ratio >= threshold):
                row["near_duplicate_of"] = prior["product_id"]
                row["near_duplicate_reason"] = "同封面" if same_cover else f"标题相似度{ratio:.2f}"
                break


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("details_json")
    parser.add_argument("--out", required=True)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--sales-min", type=float, default=100)
    parser.add_argument("--sales-max", type=float, default=5000)
    parser.add_argument("--rating-min", type=float, default=4.5)
    parser.add_argument("--card-min", type=float, default=0.40)
    parser.add_argument("--fallback-ratio", type=float, default=0.90)
    parser.add_argument("--sales-over-ratio-min", type=float, default=0.40)
    parser.add_argument("--near-duplicate-threshold", type=float, default=0.92)
    parser.add_argument("--near-duplicate-policy", choices=("drop", "mark"), default="drop")
    parser.add_argument("--rank-mode", choices=("auto", "sale", "new"), default="auto",
                        help="auto=按 source_lists 自动分流：销量榜走 7 天规则、新品榜走 3 天专项规则")
    parser.add_argument("--new-tail-ratio", type=float, default=0.90,
                        help="新品榜末点/首点下限（SKILL 6.5，默认 0.90）")
    parser.add_argument("--audit-out", default="")
    args = parser.parse_args()

    source = json.loads(Path(args.details_json).read_text(encoding="utf-8"))
    if isinstance(source, dict):
        source = source.get("items", [])
    rows = [
        classify(
            item,
            args.sales_min,
            args.sales_max,
            args.rating_min,
            args.card_min,
            args.fallback_ratio,
            args.sales_over_ratio_min,
            rank_mode=args.rank_mode,
            new_tail_ratio=args.new_tail_ratio,
        )
        for item in source
    ]
    mark_near_duplicates(rows, args.near_duplicate_threshold)

    passes = sorted(
        [row for row in rows if row["status"] == "正式通过"],
        key=lambda row: (
            row["near_duplicate_of"] is None,
            row.get("trend_ratio") or 0,
            row["seven_day_units"] or 0,
        ),
        reverse=True,
    )
    observers = sorted(
        [row for row in rows if row["status"] != "正式通过"],
        key=lambda row: (len(row["failure_reasons"]), -(row["seven_day_units"] or 0)),
    )
    def selectable(row):
        return args.near_duplicate_policy == "mark" or not row.get("near_duplicate_of")

    eligible_passes = [row for row in passes if selectable(row)]
    eligible_observers = [row for row in observers if selectable(row)]
    selected = (eligible_passes + eligible_observers)[: args.limit]
    for index, row in enumerate(selected, 1):
        row["rank"] = index

    selected_ids = {row["product_id"] for row in selected}
    for row in rows:
        row["selected"] = row["product_id"] in selected_ids
        row["selection_excluded_reason"] = ""
        if not row["selected"] and row.get("near_duplicate_of"):
            row["selection_excluded_reason"] = "near-duplicate-awaiting-manual-review"

    audit_path = Path(args.audit_out) if args.audit_out else Path(args.out).with_name(
        Path(args.out).stem + "_audit.json"
    )
    audit_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    Path(args.out).write_text(json.dumps(selected, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({
        "source_rows": len(source),
        "rank_mode": args.rank_mode,
        "rule_modes": {m: sum(1 for r in rows if r.get("rule_mode") == m)
                       for m in sorted({r.get("rule_mode") for r in rows if r.get("rule_mode")})},
        "formal_pass": len(passes),
        "eligible_formal_pass": len(eligible_passes),
        "observation": len(observers),
        "eligible_observation": len(eligible_observers),
        "selected": len(selected),
        "near_duplicates_excluded": sum(1 for row in rows if not row["selected"] and row.get("near_duplicate_of")),
        "pass_ids": [row["product_id"] for row in eligible_passes],
        "audit_out": str(audit_path),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
