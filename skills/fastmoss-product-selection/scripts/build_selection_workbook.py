#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the fixed 27-column FastMoss selection x 1688 sourcing workbook."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.table import Table, TableStyleInfo

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


HEADERS = [
    "排名", "商品名称", "商品ID", "评分", "总销量", "近7天销量", "商品卡销量占比",
    "日期1", "日期2", "日期3", "日期4", "日期5", "日期6", "日期7",
    "前3日均值", "后3日均值", "走势结论", "入选判定", "FastMoss链接",
    "1688商品链接", "1688展示标题", "页面展示价", "匹配等级", "差异与采购注意",
    "数据证据等级", "1688匹配得分", "1688评分说明",
]

ALLOWED_STATUS = {"正式通过", "观察", "淘汰", "淘汰-疑似赠品链接", "观察-待核验"}
SCORE_GRADES = {"A", "A-", "B+", "B", "B-"}


def as_number(value: Any) -> float | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return None


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_items(path: Path | None) -> list[dict[str, Any]]:
    if not path:
        return []
    data = read_json(path)
    if isinstance(data, dict):
        data = data.get("items") or data.get("offers") or []
    return list(data)


def consistency_error(score: float, grade: str, notes: str) -> str | None:
    grade = grade.strip().upper()
    contradiction = bool(re.search(r"关键|矛盾|扣分|降级", notes)) and not bool(
        re.search(r"[无未没][^。；\n]{0,10}?(?:矛盾|扣分|降级|关键)", notes)
    )
    if score >= 85 and grade != "A" and not contradiction:
        return "85-100 分必须为 A，除非评分说明明确记录关键矛盾"
    if 75 <= score < 85 and grade == "A":
        return "75-84 分不能标 A"
    if 70 <= score < 75 and grade in {"A", "A-"}:
        return "70-74 分不能标 A/A-"
    if 50 <= score < 70 and grade in {"A", "A-", "B+"}:
        return "50-69 分不能标 A/A-/B+"
    if score < 50 and grade != "B-":
        return "低于 50 分必须标 B-"
    return None


def offer_key(item: dict[str, Any]) -> str:
    return str(item.get("product_id") or item.get("id") or "")


def offer_url(item: dict[str, Any]) -> str:
    return str(
        item.get("offer_url")
        or item.get("url")
        or item.get("detail_url")
        or ""
    ).strip()


def normalize_offer(item: dict[str, Any] | None) -> dict[str, Any]:
    if not item:
        return {
            "url": "",
            "title": "未匹配",
            "price": "未匹配",
            "grade": "未匹配",
            "score": None,
            "note": "已按主图、备选图及授权标题补搜执行，未找到相关货源。",
            "score_note": "无相关 1688 offer，不评分。",
            "evidence": "需求=B；货源=未匹配；内容=C",
        }

    url = offer_url(item)
    blocked = bool(item.get("blocked"))
    opened = bool(item.get("detail_opened"))
    # 显式「未匹配」：保留具体原因，不进入评分校验
    if not url and str(item.get("match_grade") or "").strip() in ("未匹配", "C-", "unmatched"):
        return {
            "url": "",
            "title": "未匹配",
            "price": "未匹配",
            "grade": "未匹配",
            "score": None,
            "note": str(item.get("match_note") or item.get("note") or "未找到相关货源。"),
            "score_note": str(item.get("score_note") or "无相关 1688 offer，不评分。"),
            "evidence": str(item.get("evidence") or "需求=B；货源=未匹配；内容=C"),
        }
    evidence = str(item.get("evidence") or item.get("evidence_grade") or "")
    source_is_open = opened and not blocked and "A" in evidence
    if url and not source_is_open:
        reason = "1688 详情页被安全验证阻断" if blocked else "1688 详情页尚未打开或未取得 A 级页面证据"
        return {
            "url": url,
            "title": str(item.get("title") or item.get("candidate_title") or "待核验"),
            "price": as_number(item.get("price")) if as_number(item.get("price")) is not None else "待核验",
            "grade": "待核验",
            "score": None,
            "note": f"{reason}；候选仅作 C 级线索，不得当同款。",
            "score_note": "未完成 offer 详情核验，不评分、不设匹配等级。",
            "evidence": "需求=B；货源=C；内容=C",
        }

    grade = str(item.get("match_grade") or item.get("grade") or "待核验").strip()
    score = as_number(item.get("match_score") if "match_score" in item else item.get("score"))
    score_note = str(item.get("score_note") or item.get("scoreNote") or "").strip()
    note = str(item.get("match_note") or item.get("note") or "").strip()
    if grade not in SCORE_GRADES or score is None:
        raise ValueError(f"已打开的 1688 offer 必须提供 A/A-/B+/B/B- 等级和 0-100 分数：{url}")
    mismatch = consistency_error(score, grade, score_note)
    if mismatch:
        raise ValueError(f"1688 分数与等级不一致：{url}；{mismatch}")
    if not score_note:
        raise ValueError(f"已评分 offer 缺少七维扣分说明：{url}")
    return {
        "url": url,
        "title": str(item.get("title") or item.get("candidate_title") or "未提供"),
        "price": as_number(item.get("price")) if as_number(item.get("price")) is not None else "未提供",
        "grade": grade,
        "score": round(score, 1),
        "note": note or "页面详情已打开；采购前仍需确认价格阶梯、MOQ、库存和变体。",
        "score_note": score_note,
        "evidence": evidence or "需求=B；货源=A；内容=C",
    }


def date_label(value: Any) -> str:
    text = str(value or "").strip()
    try:
        parsed = date.fromisoformat(text[:10])
    except ValueError as exc:
        raise ValueError(f"无效日销量日期：{text!r}") from exc
    return f"{parsed.month}/{parsed.day}"


def trend_text(row: dict[str, Any]) -> str:
    failures = [str(x) for x in row.get("failure_reasons") or []]
    trend_failures = [
        x for x in failures
        if any(key in x for key in ("零销量", "出单天数", "连续2天", "后3日", "冲高", "过山车"))
    ]
    if trend_failures:
        return "不通过：" + "；".join(trend_failures)
    label = str(row.get("trend_label") or "").strip()
    prefix = (label + "：") if label else "增长或平稳："
    return prefix + "7天每日有销量，后3日均值≥前3日均值×90%"


def scan_summary(meta: dict[str, Any]) -> str:
    explicit = str(meta.get("scan_summary") or "").strip()
    if explicit:
        return explicit
    scan = meta.get("scan_metadata") or {}
    if not scan:
        return "扫描模式：未提供"
    parts = [f"扫描模式：{scan.get('mode', '未提供')}"]
    for key, label in (("sales", "销量榜"), ("new_products", "新品榜")):
        source = scan.get(key) or {}
        if source:
            parts.append(
                f"{label} {source.get('pages_collected', '?')} 页，停止原因 {source.get('stop_reason', '未提供')}"
            )
    return "；".join(parts)


def validate_input(meta: dict[str, Any], rows: list[dict[str, Any]], offers: dict[str, dict[str, Any]], allow_near: bool):
    if not rows:
        raise ValueError("rows 不能为空")
    seen_ids = set()
    all_dates = None
    for index, row in enumerate(rows, start=1):
        pid = str(row.get("product_id") or "")
        if not pid.isdigit():
            raise ValueError(f"第 {index} 行 product_id 必须是纯数字文本")
        if pid in seen_ids:
            raise ValueError(f"product_id 重复：{pid}")
        seen_ids.add(pid)
        status = str(row.get("status") or "")
        if status not in ALLOWED_STATUS:
            raise ValueError(f"第 {index} 行状态不受支持：{status!r}")
        if row.get("near_duplicate_of") and not allow_near:
            raise ValueError(f"第 {index} 行是近似重复候选 {row.get('near_duplicate_of')}，需人工确认或使用 --allow-near-duplicates")
        days = list(row.get("days") or [])
        dates = list(row.get("day_dates") or [])
        if len(days) != 7 or len(dates) != 7:
            raise ValueError(f"第 {index} 行必须有 7 个日期和 7 个日销量")
        if sum(int(x) for x in days) != int(row.get("seven_day_units")):
            raise ValueError(f"第 {index} 行近7天销量与逐日销量合计不一致")
        labels = tuple(date_label(x) for x in dates)
        if all_dates is None:
            all_dates = labels
        elif labels != all_dates:
            raise ValueError("所有商品必须使用同一组连续 7 天日期")
        offer = offers.get(pid)
        normalized = normalize_offer(offer)
        if normalized["url"] and "1688.com/offer/" not in normalized["url"]:
            raise ValueError(f"第 {index} 行 1688 链接不是 offer 详情链接：{normalized['url']}")
    return all_dates or tuple(f"D{i}" for i in range(1, 8))


def metadata_line(meta: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    counts = Counter(str(row.get("status") or "") for row in rows)
    count_text = " + ".join(f"{counts[k]} {k}" for k in ("正式通过", "观察", "观察-待核验") if counts[k])
    fields = [
        f"数据日期：{meta.get('data_date', '未提供')}",
        f"抓取日期：{meta.get('capture_date', date.today().isoformat())}",
        f"站点：{meta.get('market', '未提供')}",
        f"类目：{meta.get('category', '未提供')}",
        f"趋势窗口：{meta.get('trend_window', '未提供')}",
        f"扫描：{scan_summary(meta)}",
        f"门槛：{meta.get('selection_rule') or '总销量100–5,000；>5,000时近30天占比≥40%；评分≥4.5；商品卡销量占比>40%；近7天增长或平稳，优先增长'}",
        f"结果：{len(rows)}个候选={count_text or '无状态统计'}",
        "1688：主图图搜→备选图→必要时标题补搜；仅打开详情后评分",
    ]
    return "｜".join(fields)


def build(meta: dict[str, Any], rows: list[dict[str, Any]], offers: dict[str, dict[str, Any]], allow_near: bool, watermark: str = "") -> Workbook:
    date_labels = validate_input(meta, rows, offers, allow_near)
    headers = HEADERS.copy()
    headers[7:14] = list(date_labels)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "选品与货源"
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.tabColor = "0F766E"
    last_row = 3 + len(rows)

    sheet.merge_cells("A1:AA1")
    sheet["A1"] = str(meta.get("title") or f"{meta.get('market', '')} {meta.get('category', '')} TikTok Shop 选品 × 1688 货源合并表")
    sheet["A1"].font = Font(name="Arial", size=14, bold=True, color="0F172A")
    sheet["A1"].alignment = Alignment(horizontal="left", vertical="center")
    sheet.row_dimensions[1].height = 30

    sheet.merge_cells("A2:AA2")
    meta_text = metadata_line(meta, rows)
    if watermark:
        meta_text = f"{meta_text}｜接收人：{watermark}（仅限个人使用，禁止转售与外传）"
    sheet["A2"] = meta_text
    sheet["A2"].font = Font(name="Arial", size=10, italic=True, color="475569")
    sheet["A2"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    sheet.row_dimensions[2].height = 60

    header_fill = PatternFill("solid", fgColor="0F766E")
    thin_white = Side(style="thin", color="FFFFFF")
    for column, value in enumerate(headers, start=1):
        cell = sheet.cell(3, column, value)
        cell.fill = header_fill
        cell.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
        cell.border = Border(left=thin_white, right=thin_white, top=thin_white, bottom=thin_white)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    sheet.row_dimensions[3].height = 42

    thin_gray = Side(style="thin", color="D1D5DB")
    for out_index, row in enumerate(rows):
        excel_row = 4 + out_index
        pid = str(row.get("product_id") or "")
        offer = normalize_offer(offers.get(pid))
        status = str(row.get("status") or "观察")
        failure_reasons = [str(x) for x in row.get("failure_reasons") or []]
        note_parts = [str(row.get("gift_screen_note") or "赠品筛查：待人工补录三条软信号")]
        if status != "正式通过" and failure_reasons:
            note_parts.append("入选原因：" + "；".join(failure_reasons))
        if offer["note"]:
            note_parts.append(offer["note"])

        values = [
            int(row.get("rank") or out_index + 1), row.get("title") or "", f"ID:{pid}",
            as_number(row.get("rating")), as_number(row.get("total_units")),
            int(row.get("seven_day_units")), as_number(row.get("card_share")),
            *[int(x) for x in row.get("days") or []],
            as_number(row.get("first3_avg")), as_number(row.get("last3_avg")), trend_text(row), status,
            f"https://www.fastmoss.com/zh/e-commerce/detail/{pid}",
            offer["url"] or "未匹配", offer["title"], offer["price"], offer["grade"],
            "；".join(note_parts), offer["evidence"], offer["score"], offer["score_note"],
        ]
        for column, value in enumerate(values, start=1):
            cell = sheet.cell(excel_row, column, value)
            cell.font = Font(name="Arial", size=10, color="1F2937")
            cell.border = Border(left=thin_gray, right=thin_gray, top=thin_gray, bottom=thin_gray)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            if out_index % 2 == 1:
                cell.fill = PatternFill("solid", fgColor="F0FDFA")
        sheet.row_dimensions[excel_row].height = 64
        for column in (1, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 23, 26):
            sheet.cell(excel_row, column).alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        id_cell = sheet.cell(excel_row, 3)
        id_cell.number_format = "@"
        id_cell.font = Font(name="Arial", size=10, color="1F2937")
        fastmoss_cell = sheet.cell(excel_row, 19)
        fastmoss_cell.hyperlink = fastmoss_cell.value
        fastmoss_cell.value = "打开FastMoss"
        fastmoss_cell.font = Font(name="Arial", size=10, color="2563EB", underline="single")
        source_cell = sheet.cell(excel_row, 20)
        if offer["url"]:
            source_cell.hyperlink = offer["url"]
            source_cell.value = "打开1688"
            source_cell.font = Font(name="Arial", size=10, color="2563EB", underline="single")

        sheet.cell(excel_row, 4).number_format = "0.0"
        sheet.cell(excel_row, 5).number_format = "#,##0"
        sheet.cell(excel_row, 6).number_format = "#,##0"
        sheet.cell(excel_row, 7).number_format = "0.00%"
        for column in range(8, 17):
            sheet.cell(excel_row, column).number_format = "#,##0.0"
        if isinstance(offer["price"], (int, float)):
            sheet.cell(excel_row, 22).number_format = '"¥"#,##0.00'
        if isinstance(offer["score"], (int, float)):
            sheet.cell(excel_row, 26).number_format = "0"

    table = Table(displayName="FastMossSelectionTable", ref=f"A3:AA{last_row}")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showFirstColumn=False, showLastColumn=False, showRowStripes=False, showColumnStripes=False)
    sheet.add_table(table)
    sheet.freeze_panes = "D4"
    sheet.auto_filter.ref = f"A3:AA{last_row}"

    grade_range = f"W4:W{last_row}"
    formats = {
        "A": ("DCFCE7", "166534"), "A-": ("ECFCCB", "3F6212"),
        "B+": ("FEF3C7", "92400E"), "B": ("FFEDD5", "9A3412"),
        "B-": ("FEE2E2", "991B1B"), "待核验": ("E5E7EB", "374151"), "未匹配": ("F3F4F6", "6B7280"),
    }
    for grade, (fill, color) in formats.items():
        sheet.conditional_formatting.add(
            grade_range,
            CellIsRule(operator="equal", formula=[f'"{grade}"'], fill=PatternFill("solid", fgColor=fill), font=Font(bold=True, color=color)),
        )

    widths = {
        "A": 7, "B": 43, "C": 23, "D": 8, "E": 10, "F": 10, "G": 15,
        "H": 9, "I": 9, "J": 9, "K": 9, "L": 9, "M": 9, "N": 9,
        "O": 11, "P": 11, "Q": 40, "R": 13, "S": 15, "T": 15, "U": 40,
        "V": 13, "W": 13, "X": 56, "Y": 26, "Z": 12, "AA": 52,
    }
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width

    default_notes = meta.get("notes") or [
        "FastMoss 为第三方估算/记录值；本表销量与商品卡占比不等同 TikTok Shop 后台结算数据。",
        "1688 页面展示价、MOQ、库存和实时优惠可能变化；采购前必须重新询价并核验供应商资质、材质、质检和包装标签。",
        "图搜候选或标题搜索卡片只作 C 级线索；未打开详情不得评分或当成同款。",
        "1688 匹配得分只表示当前页面可见证据下的货源相似度，不证明同厂、同质量、同授权或可持续供货。",
        "赠品筛查：标题硬排除直接淘汰；未硬命中但至少 2 条软信号标“淘汰-疑似赠品链接”，1 条标“观察-待核验”。",
    ]
    note_start = last_row + 2
    for offset, note in enumerate(default_notes):
        row = note_start + offset
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=27)
        sheet.cell(row, 1, f"说明{offset + 1}：{note}")
        sheet.cell(row, 1).font = Font(name="Arial", size=9, color="475569")
        sheet.cell(row, 1).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        sheet.row_dimensions[row].height = 30

    if watermark:
        wm_row = note_start + len(default_notes) + 1
        label = f"使用限制：本表仅授权 {watermark} 个人使用，禁止转售、二次分发与转发；外流可凭本标记追溯来源。"
        sheet.merge_cells(start_row=wm_row, start_column=1, end_row=wm_row, end_column=27)
        sheet.cell(wm_row, 1, label)
        sheet.cell(wm_row, 1).font = Font(name="Arial", size=9, bold=True, color="991B1B")
        sheet.cell(wm_row, 1).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        sheet.row_dimensions[wm_row].height = 30

        sheet.oddHeader.right.text = f"仅供 {watermark} 使用 · 禁止外传"
        sheet.oddHeader.right.size = 9
        sheet.oddHeader.right.color = "991B1B"
        sheet.oddFooter.center.text = f"本表由 {watermark} 接收｜禁止转售与二次分发"
        sheet.oddFooter.center.size = 8
        sheet.oddFooter.center.color = "6B7280"

        props = workbook.properties
        props.creator = f"fastmoss-product-selection / issued to {watermark}"
        props.lastModifiedBy = watermark
        props.title = str(sheet["A1"].value or "")
        props.subject = "TikTok Shop 选品 x 1688 货源合并表（仅限个人使用）"
        props.description = f"本文件授权给 {watermark} 个人使用，禁止转售、二次分发与转发。"
        props.keywords = f"watermark:{watermark};personal-use-only"
        props.category = "仅供个人学习与自用"

    return workbook


def save_atomic(workbook: Workbook, output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_name(output.stem + ".tmp" + output.suffix)
    workbook.save(tmp)
    try:
        os.replace(tmp, output)
        return output
    except PermissionError:
        fallback = output.with_name(output.stem + "_v2" + output.suffix)
        os.replace(tmp, fallback)
        return fallback


def print_template() -> None:
    template = {
        "title": "<站点> <类目> TikTok Shop 选品 × 1688 货源合并表",
        "market": "<站点>", "category": "<类目>", "data_date": "YYYY-MM-DD", "capture_date": "YYYY-MM-DD",
        "trend_window": "YYYY-MM-DD至YYYY-MM-DD", "scan_summary": "销量榜 X 页；新品榜 Y 页；停止原因…",
        "selection_rule": "总销量100–5,000；>5000时近30天占比≥40%；评分≥4.5；商品卡销量占比>40%；近7天增长或平稳（优先增长），排除触底过山车…",
        "rows": "使用 classify_candidates.py 输出；每行须含 product_id/title/status/days/day_dates/failure_reasons",
        "offers": "使用 --offers <json>；只有 detail_opened=true 且 evidence 含 A 的 offer 才能评分",
        "watermark": "<接收人姓名或编号>（可选；按人发放时填，写入标题行/表尾/页眉页脚/文档属性）",
    }
    print(json.dumps(template, ensure_ascii=False, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description="生成固定 27 列 FastMoss 选品与 1688 货源 XLSX")
    parser.add_argument("input", nargs="?", help="selection input JSON")
    parser.add_argument("--offers", default="", help="1688 matched/verified offers JSON")
    parser.add_argument("--out", default="", help="output XLSX path")
    parser.add_argument("--allow-near-duplicates", action="store_true", help="人工确认后允许近似重复行入表")
    parser.add_argument("--watermark", default="", help="接收人标识（姓名/编号）；写入标题行、表尾、页眉页脚与文档属性，用于追溯外流来源")
    parser.add_argument("--print-template", action="store_true", help="打印输入 JSON 模板")
    args = parser.parse_args()
    if args.print_template:
        print_template()
        return 0
    if not args.input or not args.out:
        parser.error("input 和 --out 均为必填")

    data = read_json(Path(args.input))
    if isinstance(data, list):
        raise ValueError("输入应为对象，至少包含 rows、market、category；可直接引用 classify 的 _audit.json 后裁剪 rows")
    meta = data
    rows = data.get("rows") or data.get("items") or []
    offer_items = read_items(Path(args.offers)) if args.offers else data.get("offers") or []
    offers = {offer_key(item): item for item in offer_items if offer_key(item)}
    workbook = build(meta, rows, offers, args.allow_near_duplicates, args.watermark)
    saved = save_atomic(workbook, Path(args.out))
    print(f"saved: {saved}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
