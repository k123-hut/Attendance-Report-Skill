# 月度考勤报告口径

## Principle

Separate facts from payroll judgments.

- Facts: check-in/check-out times, attendance API result codes, invalid users, unauthorized users, and overtime shift segments.
- Payroll judgments: paid leave, unpaid absence, legal holiday pay, compensatory leave balance, and overtime wage eligibility.

When the approval form schema or company policy is unavailable, mark totals as `需HR核对`.

## Attendance Result Codes

Treat these as normal or non-problematic:

- `Normal`: normal clock result.
- `NoNeedCheck`: no punch required.
- `SystemCheck`: legacy system check-in. Keep as fact; ask HR if this should count as attendance.

Treat these as abnormal:

- `Late`: late.
- `Early`: early leave.
- `Lack`: missing card.
- `Todo`: not yet punched or no punch.

Supplements that may explain an abnormal result:

- `Leave`: leave.
- `Travel`: business trip.
- `GoOut`: out-of-office.
- `CardReplacement`: approved card replacement.
- `CardReplacementApplication`: card replacement pending.
- `ShiftChange`: shift change.
- `ManagerModification`: manager adjustment.
- `FieldPunch`: field punch.

## Default Monthly Metrics

Employee-level totals:

- `出勤天数`: count dates with evidence of attendance on normal shift segments.
- `缺勤候选天数`: count dates where normal shift segments have no valid punch and no supplement explaining the absence.
- `考勤异常日期`: list dates with late, early, lack, todo, missing records, or unresolved supplements.
- `每日打卡时间`: include first check-in and last check-out timestamps found for the date.
- `加班候选天数`: count dates containing at least one `task_shift_type=1` segment.
- `法定假期休假天数`: set to `需HR核对` unless holiday calendar and attendance group schedule are available.
- `调休天数`: set to `需HR核对` unless compensatory-leave approval records are merged.
- `请假天数`: set to `需HR核对` unless leave approval records are merged.

## Recommended Better Scheme

For payroll accuracy, keep one Feishu Base or CSV roster with these fields:

- employee_no
- employee_id
- employee_name
- department
- employment_status
- payroll_included
- default_attendance_group

The script accepts CSV headers:

```csv
employee_no,employee_id,employee_name,department,employment_status,payroll_included,default_attendance_group
1001,,张三,运营部,在职,是,默认考勤组
1002,,李四,直播部,试用期,是,门店考勤组
1003,,王五,运营部,离职,否,默认考勤组
```

Use `employee_no` as the first choice if the company already maintains工号. Use `employee_id` only if the attendance query is configured with `employee_type=employee_id`.

Create a monthly closing workflow:

1. T-3 working days: generate draft report and send HR group.
2. T-2 working days: HR reviews unresolved items and approval mismatches.
3. T-1 working day: regenerate final report after corrections.
4. Payroll day: archive raw JSON, summary Markdown, detail CSV, and HR confirmation message link.

This reduces repeated manual reconciliation and keeps a traceable payroll audit package.
