from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from openpyxl import load_workbook

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


COMMON_HEADERS = [
    "排名",
    "商品名称",
    "商品ID",
    "评分",
    "总销量",
    "近7天销量",
    "商品卡销量占比",
    "日期1",
    "日期2",
    "日期3",
    "日期4",
    "日期5",
    "日期6",
    "日期7",
    "前3日均值",
    "后3日均值",
    "走势结论",
    "入选判定",
    "FastMoss链接",
]

SOURCE_HEADERS = [
    "1688商品链接",
    "1688展示标题",
    "页面展示价",
    "匹配等级",
    "差异与采购注意",
]

def header_index(headers: list[object], name: str) -> int | None:
    for index, value in enumerate(headers, start=1):
        if value == name:
            return index
    return None


NEGATED_CONTRADICTION = re.compile(r"[无未没][^。；\n]{0,10}?(?:矛盾|扣分|降级|关键)")


def documents_contradiction(notes: str) -> bool:
    if not any(term in notes for term in ("关键", "矛盾", "扣分", "降级")):
        return False
    # 「无关键矛盾」「未发现扣分」等否定表述不算记录了矛盾
    return NEGATED_CONTRADICTION.search(notes) is None


def consistency_error(score: float, grade: str, notes: str) -> str | None:
    grade = grade.strip().upper()
    if score >= 85 and grade != "A":
        if not documents_contradiction(notes):
            return "scores 85-100 require grade A unless a critical contradiction is documented in the scoring notes"
    if 75 <= score < 85 and grade == "A":
        return "scores 75-84 cannot use match grade A"
    if 70 <= score < 75 and grade in {"A", "A-"}:
        return "scores 70-74 cannot use match grade A or A-"
    if 50 <= score < 70 and grade in {"A", "A-", "B+"}:
        return "scores 50-69 cannot use match grade A, A-, or B+"
    if score < 50 and grade != "B-":
        return "scores below 50 require match grade B-"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate the FastMoss selection workbook format.")
    parser.add_argument("workbook")
    args = parser.parse_args()

    path = Path(args.workbook)
    workbook = load_workbook(path, data_only=False)
    if len(workbook.sheetnames) != 1:
        raise ValueError(f"Expected one worksheet, found {len(workbook.sheetnames)}")
    sheet = workbook[workbook.sheetnames[0]]

    headers = [sheet.cell(3, column).value for column in range(1, sheet.max_column + 1)]
    # 逐日销量列由表头文字定位，允许列数与固定顺序不同
    day_columns = [
        index
        for index, name in enumerate(headers, start=1)
        if isinstance(name, str) and re.fullmatch(r"\d{1,2}/\d{1,2}", name.strip())
    ]
    if headers[:7] != COMMON_HEADERS[:7]:
        raise ValueError("Columns A:G do not match the required order")
    if headers[14:19] != COMMON_HEADERS[14:19]:
        raise ValueError("Columns O:S do not match the required order")
    has_source = len(headers) >= 20 and headers[19] == SOURCE_HEADERS[0]
    if has_source and headers[19:24] != SOURCE_HEADERS:
        raise ValueError("Columns T:X do not match the required 1688 source fields")

    data_grade_col = header_index(headers, "数据证据等级")
    match_score_col = header_index(headers, "1688匹配得分")
    match_note_col = header_index(headers, "1688评分说明")
    new_format = (
        data_grade_col is not None
        or match_score_col is not None
        or match_note_col is not None
    )
    if new_format:
        if data_grade_col is None:
            raise ValueError("New-format workbook is missing the 数据证据等级 column")
        if has_source and match_score_col is None:
            raise ValueError("New-format sourcing workbook is missing the 1688匹配得分 column")
        if has_source and match_note_col is None:
            raise ValueError("New-format sourcing workbook is missing the 1688评分说明 column")

    data_rows = []
    for row in range(4, sheet.max_row + 1):
        if isinstance(sheet.cell(row, 1).value, (int, float)):
            data_rows.append(row)
    if not data_rows:
        raise ValueError("No data rows found starting at row 4")

    errors = []
    for row in data_rows:
        product_id = str(sheet.cell(row, 3).value or "")
        if not product_id.startswith("ID:") or not product_id[3:].isdigit():
            errors.append(f"C{row}: product ID must be text beginning with ID:")
        fastmoss_link = sheet.cell(row, 19).hyperlink
        if not fastmoss_link or "fastmoss.com" not in str(fastmoss_link.target):
            errors.append(f"S{row}: missing FastMoss hyperlink")
        elif product_id[3:] not in str(fastmoss_link.target):
            errors.append(f"S{row}: FastMoss link does not contain product ID")
        if has_source:
            source_link = sheet.cell(row, 20).hyperlink
            match_grade = str(sheet.cell(row, 23).value or "").strip()
            unmatched = any(term in match_grade for term in ("未匹配", "无匹配", "候选不足", "未找到"))
            pending = "待核验" in match_grade
            if source_link and "1688.com" not in str(source_link.target):
                errors.append(f"T{row}: 1688 hyperlink does not point to 1688.com")
            elif not source_link and not unmatched and not pending:
                errors.append(f"T{row}: missing 1688 hyperlink")
        if data_grade_col is not None:
            grade_value = sheet.cell(row, data_grade_col).value
            if not isinstance(grade_value, str) or not re.search(r"[ABCD]", grade_value):
                errors.append(f"{data_grade_col}{row}: data evidence grade must contain A/B/C/D")
        if match_score_col is not None:
            score_value = sheet.cell(row, match_score_col).value
            match_grade = str(sheet.cell(row, 23).value or "").strip()
            unmatched = any(term in match_grade for term in ("未匹配", "无匹配", "候选不足", "未找到"))
            pending = "待核验" in match_grade
            if (unmatched or pending) and (score_value is None or score_value == ""):
                score = None
            elif (unmatched or pending) and score_value not in (None, ""):
                errors.append(f"{match_score_col}{row}: {match_grade} rows must leave match score blank")
                score = None
            else:
                try:
                    score = float(score_value)
                    if not 0 <= score <= 100:
                        raise ValueError
                except (TypeError, ValueError):
                    errors.append(f"{match_score_col}{row}: match score must be numeric 0-100 or blank for an unmatched row")
                    score = None
            if score is not None:
                note_value = sheet.cell(row, match_note_col).value if match_note_col else ""
                mismatch = consistency_error(score, match_grade, str(note_value or ""))
                if mismatch:
                    errors.append(f"{match_score_col}{row}: {mismatch}")
        if match_note_col is not None:
            note_value = sheet.cell(row, match_note_col).value
            if not isinstance(note_value, str) or not note_value.strip():
                errors.append(f"{match_note_col}{row}: 1688 scoring notes cannot be blank")
        try:
            total_7d = int(sheet.cell(row, 6).value)
            daily_total = sum(int(sheet.cell(row, column).value or 0) for column in day_columns)
            if total_7d != daily_total:
                errors.append(f"F{row}: 7-day total {total_7d} != daily sum {daily_total}")
        except (TypeError, ValueError):
            values = [sheet.cell(row, column).value for column in day_columns]
            errors.append(
                f"F{row}: 7-day total or daily values are not numeric "
                f"(total={sheet.cell(row, 6).value!r}, day_columns={day_columns}, values={values!r})"
            )

    if errors:
        print("FAIL")
        for error in errors:
            print(f"- {error}")
        return 1

    print(
        f"PASS: {len(data_rows)} rows; source_columns={'yes' if has_source else 'no'}; "
        f"new_format={'yes' if new_format else 'no'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
