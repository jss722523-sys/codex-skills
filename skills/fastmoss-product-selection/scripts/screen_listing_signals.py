#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""候选有效性筛查：赠品/占位链接过滤（硬排除 + 3 条软信号）。

规则版本：2026-10-27
  硬排除命中            -> 淘汰
  未硬命中，软信号 >= 2 -> 淘汰-疑似赠品链接
  软信号 == 1           -> 观察-待核验
  软信号 == 0           -> PASS（才进入销量/评分/商品卡/趋势门槛）

三条软信号（各记 1，不重复计数）：
  1. 主图看不出商品主体和品类（只有包装/文字卡/赠品提示/结算画面/必须读标题才能猜）
  2. 评分缺失、评论数为 0 或未显示
  3. 标题像订单提示、随机赠品、加购项或内部占位文案

用法：
  python screen_listing_signals.py <candidates.json> [--region TH] [--out screened.json]
  python screen_listing_signals.py --self-test

输入 JSON：数组，每项至少含 id、title；可选 rating、reviews、
           image_ok（true/false，人工核验主图后填）、image_note。
           缺 image_ok 视为未核验：不计分，输出标记 image_pending。
"""
import argparse
import json
import re
import sys

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HARD_COMMON = [
    "thank you for your purchase",
    "mystery free gift",
    "gift add on",
    "赠品",
    "补差价",
    "运费专拍",
    "样品专拍",
    "测试链接",
    "空盒",
    "仅包装",
]

HARD_REGION = {
    "VN": [
        "thiệp cảm ơn",
        "giấy hướng dẫn sử dụng",
        "quà tặng",
        "bù chênh lệch",
        "phí vận chuyển",
        "mẫu thử",
    ],
    "TH": [
        "ขอบคุณ",
        "ของแถม",
        "จ่ายส่วนต่าง",
        "ชำระส่วนต่าง",
        "ค่าจัดส่ง",
        "สินค้าตัวอย่าง",
        "ลิงก์ทดสอบ",
        "กล่องเปล่า",
        "เฉพาะบรรจุภัณฑ์",
    ],
}

# 正常礼盒/促销词形：先摘掉再匹配，避免误杀
EXEMPT_PATTERNS = [
    r"gift\s*set",
    r"gift\s*box",
    r"礼盒",
    r"แถม",        # 买一送一
    r"ของขวัญ",    # 礼品
]

# 标题自然度启发式（未硬命中时才看）
UNNATURAL_PATTERNS = [
    (r"\(?\s*live\s*\)?\s*sl[-\s]?\d+", "直播占位文案"),
    (r"รอเปิดราคา", "直播等开价"),
    (r"กำลังอธิบายสินค้า", "主播正在讲解"),
    (r"^\s*[\d\W]{1,6}\s*$", "纯数字或符号"),
    (r"^(test|demo|placeholder|sample\s*link)", "测试/占位"),
]


def norm(s):
    return (s or "").strip().lower()


def strip_exempt(title_low):
    t = title_low
    for pat in EXEMPT_PATTERNS:
        t = re.sub(pat, " ", t)
    return t


def hard_hits(title, region):
    raw = norm(title)
    if not raw:
        return []
    cleaned = strip_exempt(raw)
    words = list(HARD_COMMON) + HARD_REGION.get((region or "").upper(), [])
    return [w for w in words if w in cleaned]


def unnatural_hits(title):
    raw = norm(title)
    out = []
    for pat, label in UNNATURAL_PATTERNS:
        if re.search(pat, raw, re.I):
            out.append(label)
    return out


def screen(item, region):
    title = item.get("title") or item.get("name") or ""
    hard = hard_hits(title, region)

    signals = []
    # 1. 主图（需人工核验后填 image_ok）
    image_ok = item.get("image_ok")
    image_pending = image_ok is None
    if image_ok is False:
        signals.append("主图无法一眼识别商品主体" + ("（%s）" % item["image_note"] if item.get("image_note") else ""))

    # 2. 评论与评分
    rating = item.get("rating")
    reviews = item.get("reviews")
    no_rating = rating in (None, "", 0)
    no_reviews = reviews in (None, "", 0)
    if no_rating and no_reviews:
        signals.append("评分与评论数均缺失或为 0")
    elif no_reviews:
        signals.append("评论数为 0 或未显示")
    elif no_rating:
        signals.append("评分缺失")

    # 3. 标题自然度
    unnat = unnatural_hits(title)
    if unnat:
        signals.append("标题不像正常商品名（%s）" % "、".join(unnat))

    if hard:
        verdict = "淘汰"
    elif len(signals) >= 2:
        verdict = "淘汰-疑似赠品链接"
    elif len(signals) == 1:
        verdict = "观察-待核验"
    else:
        verdict = "PASS"

    return {
        "id": str(item.get("id") or ""),
        "title": title[:120],
        "hard_hits": hard,
        "soft_signals": signals,
        "soft_count": len(signals),
        "image_pending": image_pending,
        "verdict": verdict,
        "note": "赠品筛查：%d 条软信号%s" % (
            len(signals), "（%s）" % "；".join(signals) if signals else ""),
    }


SELF_TEST = [
    # (title, rating, reviews, image_ok, region, expect)
    ("Thank you for your purchase", 5.0, 100, True, "TH", "淘汰"),
    ("Mystery Free Gift random item", 4.9, 50, True, "US", "淘汰"),
    ("赠品 补差价 专拍链接", 5.0, 10, True, "TH", "淘汰"),
    ("ของแถม ขอบคุณที่อุดหนุน", 5.0, 10, True, "TH", "淘汰"),
    # 礼盒类不能误杀
    ("Premium gift set 6 pcs skincare", 4.8, 200, True, "US", "PASS"),
    ("Gift box packaging for jewelry", 4.7, 80, True, "US", "PASS"),
    ("ชุดของขวัญ แก้วน้ำ 6 ชิ้น", 4.8, 120, True, "TH", "PASS"),
    # 买一送一促销不是赠品链接
    ("【ซื้อ 1 แถม 1】ตัวล็อกเอว", 4.7, 300, True, "TH", "PASS"),
    # 单条软信号 -> 观察
    ("ผ้าขาว ผ้าคลุมฮาโลวีน รูปภาพรีวิวการใช้งานจริง", 4.8, 49, False, "TH", "观察-待核验"),
    ("Normal necklace stainless steel", None, 0, True, "US", "观察-待核验"),
    # 两条软信号 -> 淘汰-疑似赠品链接
    ("Normal necklace stainless steel", None, 0, False, "US", "淘汰-疑似赠品链接"),
    # 直播占位 + 无评论
    ("(LIVE)SL-49 ตอนนี้แม่ค้ากำลังอธิบายสินค้าอยู่ รอเปิดราคาก่อน", 4.6, 0, True, "TH", "淘汰-疑似赠品链接"),
    # 全过
    ("หมวกเบสบอลสไตล์ผ่อนคลาย ดีไซน์เรียบง่าย", 4.8, 38, True, "TH", "PASS"),
]


def run_self_test():
    bad = 0
    for title, rating, reviews, image_ok, region, expect in SELF_TEST:
        item = {"id": "t", "title": title, "rating": rating, "reviews": reviews, "image_ok": image_ok}
        r = screen(item, region)
        ok = r["verdict"] == expect
        if not ok:
            bad += 1
        print("%s expect=%-12s got=%-12s | %s" % ("OK " if ok else "FAIL", expect, r["verdict"], title[:50]))
        if not ok:
            print("     signals:", r["soft_signals"], "hard:", r["hard_hits"])
    print("\nself-test: %d/%d passed" % (len(SELF_TEST) - bad, len(SELF_TEST)))
    return 0 if bad == 0 else 1


def main():
    ap = argparse.ArgumentParser(description="赠品/占位链接筛查")
    ap.add_argument("candidates", nargs="?")
    ap.add_argument("--region", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        sys.exit(run_self_test())
    if not args.candidates:
        ap.print_help()
        sys.exit(2)

    data = json.load(open(args.candidates, encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("items") or data.get("candidates") or []
    results = [screen(x, args.region) for x in data]

    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    for r in results:
        flag = " [主图未核验]" if r["image_pending"] else ""
        print("%-14s %d条 | %s%s" % (r["verdict"], r["soft_count"], r["id"], flag))
        if r["hard_hits"]:
            print("      硬命中:", "、".join(r["hard_hits"]))
        if r["soft_signals"]:
            print("      软信号:", "；".join(r["soft_signals"]))

    print("\n合计 %d 条：%s" % (len(results), "，".join("%s=%d" % (k, v) for k, v in sorted(counts.items()))))
    pending = [r["id"] for r in results if r["image_pending"]]
    if pending:
        print("主图待人工核验: %d 条（不计软信号，判定可能偏宽）" % len(pending))

    if args.out:
        json.dump(results, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("saved:", args.out)


if __name__ == "__main__":
    main()
