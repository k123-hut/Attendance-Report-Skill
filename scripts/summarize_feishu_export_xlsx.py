#!/usr/bin/env python3
"""Parse Feishu monthly attendance summary XLSX exports into HR check items.

This script intentionally avoids third-party Excel dependencies. It reads the
XLSX OpenXML files directly, which is enough for Feishu's exported monthly
summary sheet with two header rows and daily attendance columns.
"""

from __future__ import annotations

import argparse
import csv
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile


NS = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
OFFICE_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
ABNORMAL_KEYWORDS = [
    "缺卡",
    "尚未打卡",
    "迟到",
    "早退",
    "旷工",
    "异常",
]
REVIEW_KEYWORDS = [
    "请假",
    "调休假",
    "姨妈假",
    "加班",
    "休息打卡",
    "出差",
    "外出",
]


def colnum(cell_ref: str) -> int:
    letters = "".join(ch for ch in cell_ref if ch.isalpha())
    num = 0
    for ch in letters:
        num = num * 26 + ord(ch.upper()) - 64
    return num


def load_shared_strings(zf: ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    values = []
    for item in root.findall("a:si", NS):
        values.append(
            "".join(
                text.text or ""
                for text in item.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")
            )
        )
    return values


def cell_value(cell: ET.Element, shared: list[str]) -> str:
    value = cell.find("a:v", NS)
    if value is None:
        inline = cell.find("a:is", NS)
        if inline is None:
            return ""
        return "".join(
            text.text or ""
            for text in inline.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")
        )
    raw = value.text or ""
    if cell.attrib.get("t") == "s" and raw.isdigit():
        idx = int(raw)
        return shared[idx] if idx < len(shared) else raw
    return raw


def read_first_sheet(path: Path) -> dict[int, dict[int, str]]:
    with ZipFile(path) as zf:
        shared = load_shared_strings(zf)
        workbook = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        relmap = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}
        first_sheet = workbook.find("a:sheets", NS)[0]
        target = relmap[first_sheet.attrib[OFFICE_REL]]
        sheet_path = "xl/" + target.lstrip("/") if not target.startswith("xl/") else target
        root = ET.fromstring(zf.read(sheet_path))

    rows: dict[int, dict[int, str]] = {}
    for row in root.findall(".//a:sheetData/a:row", NS):
        row_num = int(row.attrib["r"])
        rows[row_num] = {
            colnum(cell.attrib["r"]): cell_value(cell, shared)
            for cell in row.findall("a:c", NS)
        }
    return rows


def filled_categories(row1: dict[int, str], max_col: int) -> dict[int, str]:
    categories: dict[int, str] = {}
    current = ""
    for col in range(1, max_col + 1):
        if row1.get(col):
            current = row1[col]
        categories[col] = current
    return categories


def reason_for_daily_cell(value: str) -> tuple[str, str] | None:
    value = value.strip()
    if not value:
        return None
    if value == "休息(-,-)" or value.startswith("正常(") and "缺卡" not in value and "尚未打卡" not in value and "迟到" not in value:
        return None

    found_abnormal = [word for word in ABNORMAL_KEYWORDS if word in value]
    found_review = [word for word in REVIEW_KEYWORDS if word in value]

    if found_abnormal:
        return "考勤异常", "、".join(found_abnormal)
    if found_review:
        return "工资口径需确认", "、".join(found_review)
    return None


def parse_report(path: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    rows = read_first_sheet(path)
    max_col = max(max(row.keys()) for row in rows.values() if row)
    categories = filled_categories(rows.get(1, {}), max_col)
    headers = rows.get(2, {})

    daily_cols: list[tuple[int, str]] = []
    metric_cols: dict[str, int] = {}
    for col in range(1, max_col + 1):
        category = categories.get(col, "")
        header = headers.get(col, "")
        full = f"{category}/{header}"
        if category == "每日考勤结果":
            match = DATE_RE.search(header)
            if match:
                daily_cols.append((col, match.group(1)))
        if "异常统计" in category or "加班统计" in category or "出勤统计" in category:
            metric_cols[header] = col

    items: list[dict[str, str]] = []
    employees: list[dict[str, str]] = []

    for row_num in sorted(key for key in rows.keys() if key >= 3):
        row = rows[row_num]
        name = row.get(1, "").strip()
        if not name:
            continue
        employee = {
            "姓名": name,
            "部门": row.get(3, ""),
            "员工状态": row.get(8, ""),
            "考勤组": row.get(13, ""),
            "应出勤天数": row.get(14, ""),
            "工作日出勤天数": row.get(16, ""),
            "补卡次数": row.get(24, ""),
            "迟到次数": row.get(25, ""),
            "缺勤时长(小时)": row.get(31, ""),
            "上班缺卡次数": row.get(32, ""),
            "下班缺卡次数": row.get(33, ""),
            "旷工天数": row.get(34, ""),
            "加班总时长(小时)": row.get(35, ""),
            "计调休加班(小时)": row.get(37, ""),
        }
        employees.append(employee)

        for col, day in daily_cols:
            value = row.get(col, "").strip()
            reason = reason_for_daily_cell(value)
            if reason is None:
                continue
            item_type, reason_text = reason
            items.append(
                {
                    "姓名": name,
                    "部门": employee["部门"],
                    "考勤组": employee["考勤组"],
                    "当月出勤天数": employee["工作日出勤天数"],
                    "日期": day,
                    "核对类型": item_type,
                    "核对原因": reason_text,
                    "原始结果": value,
                    "建议动作": suggest_action(value),
                }
            )
    return employees, items


def suggest_action(value: str) -> str:
    if "尚未打卡" in value:
        return "若统计日未结束，次日再导出；若已结束，找员工确认下班卡"
    if "缺卡" in value:
        return "找员工确认是否漏打卡、是否需要补卡或请假说明"
    if "迟到" in value:
        return "找员工确认迟到原因，HR判断是否扣款/豁免"
    if "早退" in value:
        return "找员工确认早退原因，HR判断是否扣款/请假"
    if "旷工" in value:
        return "优先找员工和直属负责人确认是否实际到岗或已请假"
    if "加班" in value or "休息打卡" in value:
        return "确认是否计加班费或转调休"
    if "请假" in value or "调休假" in value or "姨妈假" in value:
        return "核对审批单与工资口径天数"
    return "HR核对"


def write_csv(path: Path, rows: list[dict[str, str]], fallback_headers: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = list(rows[0].keys()) if rows else fallback_headers
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


def write_grouped_csv(path: Path, items: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = ["员工", "当月出勤天数", "日期", "核对类型", "原因", "原始结果", "建议动作"]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        current_name = None
        for item in items:
            if current_name is not None and item["姓名"] != current_name:
                writer.writerow([])
            current_name = item["姓名"]
            writer.writerow(
                [
                    item["姓名"],
                    item.get("当月出勤天数", ""),
                    item["日期"],
                    item["核对类型"],
                    item["核对原因"],
                    item["原始结果"],
                    item["建议动作"],
                ]
            )


def render_grouped_text(employees: list[dict[str, str]], items: list[dict[str, str]], max_items: int | None = None) -> str:
    by_name: dict[str, list[dict[str, str]]] = {}
    for item in items:
        by_name.setdefault(item["姓名"], []).append(item)

    lines = [
        "飞书月度汇总核对提醒",
        f"员工数：{len(employees)}",
        f"需核对员工数：{len(by_name)}",
        f"需核对日期项：{len(items)}",
        "",
    ]
    count = 0
    for name, name_items in by_name.items():
        lines.append(f"{name}")
        for item in name_items:
            if max_items and count >= max_items:
                lines.append("")
                lines.append(f"仅展示前 {max_items} 条，完整内容见表格文件。")
                return "\n".join(lines)
            lines.append(f"- {item['日期']}：{item['核对类型']}，{item['核对原因']}，{item['原始结果']}")
            count += 1
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_markdown(employees: list[dict[str, str]], items: list[dict[str, str]], max_items: int | None = None) -> str:
    by_name: dict[str, list[dict[str, str]]] = {}
    for item in items:
        by_name.setdefault(item["姓名"], []).append(item)

    shown_items = items[:max_items] if max_items else items
    lines = [
        "# 飞书月度汇总核对清单",
        "",
        f"- 员工数: {len(employees)}",
        f"- 需核对员工数: {len(by_name)}",
        f"- 需核对日期项: {len(items)}",
        "",
        "## 需要找员工核对",
        "",
        "| 员工 | 日期 | 类型 | 原始结果 | 建议动作 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in shown_items:
        lines.append(
            f"| {item['姓名']} | {item['日期']} | {item['核对类型']} | "
            f"{item['原始结果']} | {item['建议动作']} |"
        )
    if max_items and len(items) > max_items:
        lines.extend(["", f"> 只展示前 {max_items} 条，完整清单建议另发文件或分批发送。"])
    return "\n".join(lines) + "\n"


def write_markdown(path: Path, employees: list[dict[str, str]], items: list[dict[str, str]]) -> None:
    path.write_text(render_markdown(employees, items), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path, help="Feishu monthly summary XLSX export")
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--stdout-markdown", action="store_true", help="Print group-ready Markdown instead of writing files")
    parser.add_argument("--stdout-grouped-text", action="store_true", help="Print readable employee-grouped text for chat")
    parser.add_argument("--max-items", type=int, default=80, help="Max check items to include in stdout Markdown")
    args = parser.parse_args()

    employees, items = parse_report(args.input)
    if args.stdout_markdown:
        print(render_markdown(employees, items, args.max_items), end="")
        return 0
    if args.stdout_grouped_text:
        print(render_grouped_text(employees, items, args.max_items), end="")
        return 0

    if args.out_dir is None:
        raise SystemExit("--out-dir is required unless --stdout-markdown is used")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    write_csv(args.out_dir / "employee-monthly-summary.csv", employees, ["姓名"])
    write_csv(args.out_dir / "hr-check-items.csv", items, ["姓名", "日期", "核对类型", "核对原因", "原始结果", "建议动作"])
    write_grouped_csv(args.out_dir / "hr-check-items-grouped.csv", items)
    write_markdown(args.out_dir / "hr-check-summary.md", employees, items)
    print(f"Wrote {args.out_dir}")
    print(f"Employees: {len(employees)}")
    print(f"Check items: {len(items)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
