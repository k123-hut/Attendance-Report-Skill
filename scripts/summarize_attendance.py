#!/usr/bin/env python3
"""Summarize Feishu/Lark attendance user_tasks.query JSON into HR review files."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


ABNORMAL_RESULTS = {"Late", "Early", "Lack", "Todo"}
NON_ATTENDANCE_RESULTS = {"Lack", "Todo"}
EXPLAINING_SUPPLEMENTS = {
    "Leave",
    "Travel",
    "GoOut",
    "CardReplacement",
    "CardReplacementApplication",
    "ShiftChange",
    "ManagerModification",
    "FieldPunch",
}


@dataclass
class DaySummary:
    user_id: str
    employee_name: str
    day: str
    check_in_times: list[str] = field(default_factory=list)
    check_out_times: list[str] = field(default_factory=list)
    results: list[str] = field(default_factory=list)
    supplements: list[str] = field(default_factory=list)
    normal_segments: int = 0
    overtime_segments: int = 0
    abnormal_reasons: list[str] = field(default_factory=list)

    @property
    def first_check_in(self) -> str:
        return min(self.check_in_times) if self.check_in_times else ""

    @property
    def last_check_out(self) -> str:
        return max(self.check_out_times) if self.check_out_times else ""

    @property
    def has_attendance_evidence(self) -> bool:
        meaningful = [r for r in self.results if r not in NON_ATTENDANCE_RESULTS]
        return bool(self.check_in_times or self.check_out_times or meaningful)

    @property
    def is_abnormal(self) -> bool:
        return bool(self.abnormal_reasons)

    @property
    def is_absence_candidate(self) -> bool:
        if self.normal_segments == 0:
            return False
        if self.has_attendance_evidence:
            return False
        return not any(s in EXPLAINING_SUPPLEMENTS for s in self.supplements)


def load_json(path: Path) -> Any:
    text = path.read_text(encoding="utf-8-sig")
    chunks = [line for line in text.splitlines() if line.strip()]
    if len(chunks) > 1 and all(line.lstrip().startswith("{") for line in chunks):
        return [json.loads(line) for line in chunks]
    return json.loads(text)


def iter_values(obj: Any) -> list[Any]:
    if obj is None:
        return []
    if isinstance(obj, list):
        return obj
    return [obj]


def unwrap_data(obj: Any) -> list[dict[str, Any]]:
    envelopes = obj if isinstance(obj, list) else [obj]
    results: list[dict[str, Any]] = []

    for envelope in envelopes:
        if not isinstance(envelope, dict):
            continue
        candidates = [
            envelope,
            envelope.get("data"),
            envelope.get("result"),
            envelope.get("response"),
        ]
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            user_results = candidate.get("user_task_results")
            if isinstance(user_results, list):
                results.extend(x for x in user_results if isinstance(x, dict))
    return results


def collect_unresolved(obj: Any) -> list[dict[str, str]]:
    envelopes = obj if isinstance(obj, list) else [obj]
    rows: list[dict[str, str]] = []
    for envelope in envelopes:
        if not isinstance(envelope, dict):
            continue
        for candidate in [envelope, envelope.get("data"), envelope.get("result"), envelope.get("response")]:
            if not isinstance(candidate, dict):
                continue
            for key, label in [
                ("invalid_user_ids", "无效员工ID"),
                ("unauthorized_user_ids", "无权限员工ID"),
            ]:
                for user_id in iter_values(candidate.get(key)):
                    rows.append({"type": label, "user_id": str(user_id), "detail": key})
    return rows


def format_day(day: Any) -> str:
    raw = str(day)
    if len(raw) == 8 and raw.isdigit():
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    return raw


def format_ts(value: Any) -> str:
    if value in (None, ""):
        return ""
    raw = str(value)
    if not raw.isdigit():
        return raw
    ts = int(raw)
    if ts > 10_000_000_000:
        ts //= 1000
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def unique_join(values: list[str]) -> str:
    seen: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return ";".join(seen)


def load_roster(path: Path | None) -> dict[str, dict[str, str]]:
    if path is None:
        return {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows: dict[str, dict[str, str]] = {}
        for row in reader:
            user_id = (row.get("employee_no") or row.get("employee_id") or row.get("user_id") or "").strip()
            if not user_id:
                continue
            included = (row.get("payroll_included") or row.get("included") or "是").strip().lower()
            if included in {"否", "no", "false", "0", "n"}:
                continue
            rows[user_id] = {key: (value or "").strip() for key, value in row.items()}
        return rows


def summarize_day(record: dict[str, Any]) -> DaySummary:
    summary = DaySummary(
        user_id=str(record.get("user_id", "")),
        employee_name=str(record.get("employee_name", "")),
        day=format_day(record.get("day", "")),
    )

    for segment in record.get("records") or []:
        if not isinstance(segment, dict):
            continue
        shift_type = int(segment.get("task_shift_type") or 0)
        if shift_type == 1:
            summary.overtime_segments += 1
        else:
            summary.normal_segments += 1

        for side in ["check_in", "check_out"]:
            result = str(segment.get(f"{side}_result", "") or "")
            supplement = str(segment.get(f"{side}_result_supplement", "") or "")
            if result:
                summary.results.append(result)
            if supplement and supplement != "None":
                summary.supplements.append(supplement)
            if result in ABNORMAL_RESULTS:
                label = "上班" if side == "check_in" else "下班"
                summary.abnormal_reasons.append(f"{label}{result}")
            if supplement in {"CardReplacementApplication"}:
                summary.abnormal_reasons.append(f"{supplement}待确认")

        in_time = format_ts((segment.get("check_in_record") or {}).get("check_time") or segment.get("check_in_shift_time"))
        out_time = format_ts((segment.get("check_out_record") or {}).get("check_time") or segment.get("check_out_shift_time"))
        if in_time:
            summary.check_in_times.append(in_time)
        if out_time:
            summary.check_out_times.append(out_time)

    if summary.normal_segments and not summary.has_attendance_evidence and not summary.supplements:
        summary.abnormal_reasons.append("无有效打卡")
    return summary


def build_outputs(
    raw: Any,
    month: str,
    roster: dict[str, dict[str, str]] | None = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]], str]:
    roster = roster or {}
    day_rows: list[dict[str, str]] = []
    employee_days: dict[tuple[str, str], list[DaySummary]] = defaultdict(list)

    for record in unwrap_data(raw):
        day = summarize_day(record)
        employee_days[(day.user_id, day.employee_name)].append(day)
        day_rows.append(
            {
                "employee_no_or_id": day.user_id,
                "employee_name": day.employee_name,
                "date": day.day,
                "first_check_in": day.first_check_in,
                "last_check_out": day.last_check_out,
                "results": unique_join(day.results),
                "supplements": unique_join(day.supplements),
                "overtime_candidate": "是" if day.overtime_segments else "",
                "absence_candidate": "是" if day.is_absence_candidate else "",
                "abnormal_reasons": unique_join(day.abnormal_reasons),
            }
        )

    employee_rows: list[dict[str, str]] = []
    unresolved_rows = collect_unresolved(raw)

    for user_id, row in roster.items():
        name = row.get("employee_name") or row.get("name") or ""
        key = (user_id, name)
        if not any(existing_user_id == user_id for existing_user_id, _ in employee_days.keys()):
            employee_days[key] = []
            unresolved_rows.append(
                {
                    "type": "总表员工无考勤返回",
                    "user_id": user_id,
                    "detail": name or user_id,
                }
            )

    for (user_id, name), days in sorted(employee_days.items(), key=lambda item: (item[0][1], item[0][0])):
        roster_row = roster.get(user_id, {})
        display_name = name or roster_row.get("employee_name") or roster_row.get("name") or ""
        attendance_days = sum(1 for day in days if day.normal_segments and day.has_attendance_evidence)
        absence_days = sum(1 for day in days if day.is_absence_candidate)
        overtime_days = sum(1 for day in days if day.overtime_segments)
        abnormal_dates = [day.day for day in days if day.is_abnormal]
        employee_rows.append(
            {
                "employee_no_or_id": user_id,
                "employee_name": display_name,
                "department": roster_row.get("department", ""),
                "employment_status": roster_row.get("employment_status", ""),
                "attendance_days": str(attendance_days),
                "absence_candidate_days": str(absence_days),
                "abnormal_dates": ";".join(abnormal_dates),
                "abnormal_date_count": str(len(abnormal_dates)),
                "overtime_candidate_days": str(overtime_days),
                "legal_holiday_leave_days": "需HR核对",
                "compensatory_leave_days": "需HR核对",
                "leave_days": "需HR核对",
            }
        )
        if abnormal_dates:
            unresolved_rows.append(
                {
                    "type": "考勤异常需核对",
                    "user_id": user_id,
                    "detail": f"{display_name}: {';'.join(abnormal_dates)}",
                }
            )

    md = render_markdown(month, employee_rows, unresolved_rows)
    return day_rows, employee_rows, unresolved_rows, md


def render_markdown(month: str, employee_rows: list[dict[str, str]], unresolved: list[dict[str, str]]) -> str:
    employee_count = len(employee_rows)
    abnormal_employees = sum(1 for row in employee_rows if row["abnormal_date_count"] != "0")
    abnormal_dates = sum(int(row["abnormal_date_count"]) for row in employee_rows)
    absence_candidates = sum(int(row["absence_candidate_days"]) for row in employee_rows)
    overtime_candidates = sum(int(row["overtime_candidate_days"]) for row in employee_rows)

    lines = [
        f"# {month} 月度考勤HR核对报告",
        "",
        "## 汇总",
        "",
        f"- 员工数: {employee_count}",
        f"- 有异常员工数: {abnormal_employees}",
        f"- 异常日期总数: {abnormal_dates}",
        f"- 缺勤候选天数: {absence_candidates}",
        f"- 加班候选天数: {overtime_candidates}",
        f"- 待处理项: {len(unresolved)}",
        "",
        "## HR需重点核对",
        "",
        "- 法定假期休假、调休、请假天数需要结合公司假期/审批数据确认。",
        "- 加班候选天数来自考勤加班班段，不等同于工资口径加班。",
        "- 缺勤候选天数仅代表没有有效打卡且未见可解释补充，需结合请假/外出/出差审批确认。",
        "",
        "## 员工汇总",
        "",
        "| 员工 | 出勤天数 | 缺勤候选 | 异常日期数 | 加班候选 | 异常日期 |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in employee_rows:
        name = row["employee_name"] or row["employee_no_or_id"]
        lines.append(
            f"| {name} | {row['attendance_days']} | {row['absence_candidate_days']} | "
            f"{row['abnormal_date_count']} | {row['overtime_candidate_days']} | {row['abnormal_dates']} |"
        )
    lines.extend(
        [
            "",
            "## 输出文件",
            "",
            "- monthly-attendance-detail.csv: 每人每日打卡明细",
            "- monthly-attendance-by-employee.csv: 每人月度汇总",
            "- unresolved-items.csv: 需HR核对或权限/员工ID问题",
        ]
    )
    return "\n".join(lines) + "\n"


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if rows:
        fieldnames = list(rows[0].keys())
    else:
        fieldnames = ["empty"]
        rows = [{"empty": ""}]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path, help="Raw JSON/NDJSON from lark-cli attendance user_tasks query")
    parser.add_argument("--month", required=True, help="Month label, e.g. 2026-05")
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--roster", type=Path, help="Optional employee master CSV with employee_no or employee_id")
    args = parser.parse_args()

    raw = load_json(args.input)
    roster = load_roster(args.roster)
    detail, employees, unresolved, markdown = build_outputs(raw, args.month, roster)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    write_csv(args.out_dir / "monthly-attendance-detail.csv", detail)
    write_csv(args.out_dir / "monthly-attendance-by-employee.csv", employees)
    write_csv(args.out_dir / "unresolved-items.csv", unresolved)
    (args.out_dir / "monthly-attendance-summary.md").write_text(markdown, encoding="utf-8")

    print(f"Wrote {args.out_dir}")
    print(f"Employees: {len(employees)}")
    print(f"Unresolved: {len(unresolved)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
