---
name: lark-monthly-attendance-report
description: 飞书月度考勤统计与HR核对通知。Use when the user asks to统计员工月度考勤、月底考勤核对、工资核算前整理出勤天数、每日打卡时间、缺勤/迟到/早退/缺卡异常、法定假期休假、请假/调休/加班天数，并把核对版报告发送到飞书群。
---

# 飞书月度考勤统计

## Goal

Generate an HR review package before payroll: a Markdown summary for the Feishu group, a detailed CSV, and a clear list of items that require HR confirmation.

Use this skill with:
- Feishu exported monthly summary `.xlsx` files when the user already downloaded a "月度汇总" attendance sheet.
- `lark-attendance` for monthly check-in task data.
- `lark-approval` when leave, compensatory leave, business trip, go-out, or overtime applications must be reconciled.
- `lark-im` when sending the final report to a Feishu group.

Read the relevant Lark skill instructions before calling `lark-cli`, especially `lark-shared` for auth and permission handling.

## Required Inputs

Confirm or infer these before running a real report:

- Month: default to the previous complete month if the user says "月底" or "本月月底前"; otherwise use the requested month.
- Employees: prefer an HR master roster CSV. Accept `employee_no`, `employee_id`, or `user_id`; the attendance API accepts at most 50 user IDs per call.
- HR group target: `chat_id` (`oc_...`) or enough group name context to search with `lark-im`.
- Output directory: default to a timestamped folder under the current workspace.
- Whether to send automatically. If unclear, generate the package first and ask before sending to the group.

## Workflow

### If the user provides Feishu's monthly summary XLSX export

Use this path first when the user says the table was exported directly from Feishu and wants to know "找哪个员工核对哪一天".

If the user wants a Feishu reminder instead of local files, prefer sending a short message plus a CSV attachment. Do not paste a large Markdown table into the group because Feishu mobile/desktop chat often wraps it into an unreadable block.

```powershell
python "C:\Users\Administrator\.codex\skills\lark-monthly-attendance-report\scripts\summarize_feishu_export_xlsx.py" `
  --input ".\月度汇总_20260501_20260529.xlsx" `
  --out-dir ".\考勤核对输出\20260501_20260529"

lark-cli im +messages-send `
  --as bot `
  --chat-id "oc_xxx" `
  --markdown "已整理成表格：按员工分组列出当月出勤天数、需要核对的日期、原因、原始结果和建议动作。请查看附件 hr-check-items-grouped.csv。"

lark-cli im +messages-send `
  --as bot `
  --chat-id "oc_xxx" `
  --file ".\考勤核对输出\20260501_20260529\hr-check-items-grouped.csv"
```

If the user explicitly wants text in the group, use `--stdout-grouped-text --max-items 30` so the message is grouped by employee with blank lines between employees.

Only write local output files when the user asks for an archive or CSV:

```powershell
python "C:\Users\Administrator\.codex\skills\lark-monthly-attendance-report\scripts\summarize_feishu_export_xlsx.py" `
  --input ".\月度汇总_20260501_20260529.xlsx" `
  --out-dir ".\考勤核对输出\20260501_20260529"
```

This produces:

- `hr-check-summary.md`: human-readable list of who to check, date, issue, and suggested action.
- `hr-check-items.csv`: one row per employee/date issue.
- `hr-check-items-grouped.csv`: best attachment for Feishu group review; includes employee, monthly attendance days, review date, issue type, reason, raw result, and suggested action. Rows are grouped by employee with blank lines between employees.
- `employee-monthly-summary.csv`: compact employee-level summary.

Flag daily cells containing `缺卡`, `尚未打卡`, `迟到`, `早退`, or `旷工` as `考勤异常`. Flag `请假`, `调休假`, `姨妈假`, `加班`, and `休息打卡` as `工资口径需确认`.

### If the user wants fresh API data

1. Check local readiness:
   - Run `lark-cli --version`.
   - Run `lark-cli schema attendance.user_tasks.query --format json` before constructing request JSON.
   - Ensure `attendance:task:readonly` is granted for attendance data.
   - For sending to a group, ensure the chosen identity can access the chat and has message scope.

2. Query attendance facts:
   - Use `employee_type=employee_no` unless the user explicitly provides employee IDs.
   - Query the full month with `check_date_from` and `check_date_to` in `yyyyMMdd`.
   - Set `need_overtime_result=true` so overtime shift segments are returned when available.
   - Chunk `user_ids` into batches of 50.
   - Save raw JSON before summarizing.

   Example shape:
   ```powershell
   lark-cli attendance user_tasks query `
     --as user `
     --params '{"employee_type":"employee_no","ignore_invalid_users":true}' `
     --data '{"check_date_from":20260501,"check_date_to":20260531,"need_overtime_result":true,"user_ids":["1001","1002"]}' `
     --page-all `
     --format json `
     --output ".\attendance_raw_2026-05.json"
   ```

3. Summarize with the bundled script:
   ```powershell
   python "C:\Users\Administrator\.codex\skills\lark-monthly-attendance-report\scripts\summarize_attendance.py" `
     --input ".\attendance_raw_2026-05.json" `
     --month 2026-05 `
     --roster ".\employee-roster.csv" `
     --out-dir ".\attendance-report-2026-05"
   ```

   If the user provides a master roster, use it as the payroll-included employee list. Employees marked `payroll_included=否` are skipped. Roster employees with no attendance API result must appear in `unresolved-items.csv` as `总表员工无考勤返回`.

4. Reconcile leave, compensatory leave, holiday, and overtime approvals when available:
   - If the company uses Feishu approval for leave/调休/加班, query approval instances for the month and attach or merge the records.
   - If the exact approval forms or codes are unknown, do not invent totals. Mark the fields as "需HR核对".
   - See `references/report-policy.md` for counting rules and uncertain fields.

5. Prepare HR review message:
   - Include month, employee count, abnormal employee count, total abnormal dates, and files produced.
   - Mention invalid or unauthorized employee IDs.
   - Keep the group message concise; leave detailed daily rows in CSV/Markdown.

6. Send to Feishu group after the package is generated:
   ```powershell
   lark-cli im +messages-send `
     --as bot `
     --chat-id "oc_xxx" `
     --markdown "@HR 请核对 2026-05 月考勤统计。异常和需确认项已列在报告中。"
   ```

## Output Standards

Produce:

- `monthly-attendance-summary.md`: group-ready HR review summary.
- `monthly-attendance-detail.csv`: one row per employee per date.
- `monthly-attendance-by-employee.csv`: one row per employee with totals, department, and employment status when roster data exists.
- `unresolved-items.csv`: invalid users, unauthorized users, missing data, and fields requiring HR confirmation.
- Raw JSON archive from `lark-cli`.

Never overwrite raw attendance data. If files already exist, create a new timestamped output folder.

## Counting Rules

Use `references/report-policy.md` when the user asks for payroll-grade definitions or when approval data must be merged.

Default facts from attendance records:

- Attendance day: a date with a normal shift segment and at least one non-empty check-in/check-out record or a non-`Todo`/non-`Lack` result.
- Abnormal date: any normal shift segment with `Late`, `Early`, `Lack`, or `Todo`, or missing expected records.
- Absence candidate: a normal shift date where both check-in and check-out are absent/lack/todo and no leave/travel/go-out supplement is present.
- Overtime day candidate: any date with a record where `task_shift_type=1`; count as candidate unless approval data confirms payroll-valid overtime.

Label anything dependent on local HR policy as candidate or needs review, not final payroll truth.

## Failure Handling

- Permission errors: extract missing scopes and follow `lark-shared`; do not keep retrying the same query.
- Unauthorized users: include them in `unresolved-items.csv` and the group summary.
- Empty month result: verify employee IDs, employee type, date range, attendance group membership, and token identity.
- CLI update notice: tell the user after finishing the current task. Update both `lark-cli` and Lark skills before relying on new APIs.
