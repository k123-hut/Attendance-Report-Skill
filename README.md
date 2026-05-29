# lark-monthly-attendance-report

Codex skill for Feishu/Lark monthly attendance review.

It can parse Feishu exported attendance monthly summary `.xlsx` files, identify which employees and dates need HR review, and send a grouped CSV result back to a Feishu group.

## Install

Copy this folder to your Codex skills directory:

```powershell
Copy-Item -Recurse . "$env:USERPROFILE\.codex\skills\lark-monthly-attendance-report"
```

Restart Codex after installing.

## Use

Ask Codex:

```text
Use lark-monthly-attendance-report to process this Feishu monthly attendance summary xlsx and send the grouped review table to my Feishu group.
```

For local parsing:

```powershell
python .\scripts\summarize_feishu_export_xlsx.py `
  --input ".\月度汇总_20260501_20260529.xlsx" `
  --out-dir ".\output"
```

The best review file is:

```text
output\hr-check-items-grouped.csv
```

It includes:

```text
员工, 当月出勤天数, 日期, 核对类型, 原因, 原始结果, 建议动作
```

## Feishu Automation

The watcher script can listen to a group for attendance export files and reply with a grouped CSV:

```powershell
python .\scripts\watch_feishu_attendance_group.py `
  --chat-id "oc_xxx" `
  --work-dir ".\watch-output"
```

The bot must be in the target group and have the required Feishu IM permissions.
