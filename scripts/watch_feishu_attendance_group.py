#!/usr/bin/env python3
"""Watch a Feishu group for attendance XLSX exports and reply with grouped CSV."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path


FILE_RE = re.compile(r'<file\s+key="([^"]+)"\s+name="([^"]+)"\s*/?>')
DEFAULT_TRIGGER = "考勤核对"


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 120, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        input=input_text,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        env=env,
    )


def send_markdown(chat_id: str, text: str) -> None:
    result = run(
        [
            "lark-cli",
            "im",
            "+messages-send",
            "--as",
            "bot",
            "--chat-id",
            chat_id,
            "--markdown",
            text,
        ],
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"send markdown failed: {result.stderr or result.stdout}")


def send_file(chat_id: str, file_path: Path) -> None:
    result = run(
        [
            "lark-cli",
            "im",
            "+messages-send",
            "--as",
            "bot",
            "--chat-id",
            chat_id,
            "--file",
            file_path.name,
        ],
        cwd=file_path.parent,
        timeout=180,
    )
    if result.returncode != 0:
        raise RuntimeError(f"send file failed: {result.stderr or result.stdout}")


def get_message(message_id: str) -> dict:
    result = run(
        [
            "lark-cli",
            "im",
            "+messages-mget",
            "--as",
            "bot",
            "--message-ids",
            message_id,
            "--format",
            "json",
        ],
        timeout=90,
    )
    if result.returncode != 0:
        raise RuntimeError(f"get message failed: {result.stderr or result.stdout}")
    return json.loads(result.stdout)


def download_file(message_id: str, file_key: str, output_dir: Path, filename: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r'[<>:"/\\|?*]+', "_", filename)
    output = output_dir / safe_name
    result = run(
        [
            "lark-cli",
            "im",
            "+messages-resources-download",
            "--as",
            "bot",
            "--message-id",
            message_id,
            "--file-key",
            file_key,
            "--type",
            "file",
            "--output",
            safe_name,
        ],
        cwd=output_dir,
        timeout=180,
    )
    if result.returncode != 0:
        raise RuntimeError(f"download file failed: {result.stderr or result.stdout}")
    return output


def summarize_xlsx(script_dir: Path, input_file: Path, out_dir: Path) -> Path:
    result = run(
        [
            sys.executable,
            str(script_dir / "summarize_feishu_export_xlsx.py"),
            "--input",
            str(input_file),
            "--out-dir",
            str(out_dir),
        ],
        timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"summarize failed: {result.stderr or result.stdout}")
    return out_dir / "hr-check-items-grouped.csv"


def extract_file(content: str) -> tuple[str, str] | None:
    match = FILE_RE.search(content or "")
    if not match:
        return None
    return match.group(1), match.group(2)


def process_event(event: dict, args: argparse.Namespace, script_dir: Path) -> None:
    chat_id = event.get("chat_id", "")
    if chat_id != args.chat_id:
        return

    content = event.get("content", "") or ""
    message_id = event.get("message_id") or event.get("id")
    message_type = event.get("message_type", "")

    if args.trigger and args.trigger not in content and message_type != "file":
        return
    if not message_id:
        return

    message = get_message(message_id)
    messages = (((message.get("data") or {}).get("messages")) or [])
    if not messages:
        return
    msg = messages[0]
    file_info = extract_file(msg.get("content", ""))
    if not file_info:
        if args.trigger in content:
            send_markdown(chat_id, "收到考勤核对请求，但这条消息里没有 Excel 附件。请把飞书导出的月度汇总 xlsx 发到群里。")
        return

    file_key, filename = file_info
    if not filename.lower().endswith(".xlsx"):
        return
    if "月度汇总" not in filename and "考勤" not in filename:
        return

    stamp = time.strftime("%Y%m%d_%H%M%S")
    work_dir = args.work_dir / stamp
    input_file = download_file(message_id, file_key, work_dir, filename)
    out_dir = work_dir / "output"
    csv_path = summarize_xlsx(script_dir, input_file, out_dir)

    send_markdown(chat_id, f"已处理 `{filename}`，按员工分组的考勤核对表见附件。")
    send_file(chat_id, csv_path)


def consume_events(args: argparse.Namespace) -> int:
    jq = f'select(.chat_id=="{args.chat_id}")'
    cmd = [
        "lark-cli",
        "event",
        "consume",
        "im.message.receive_v1",
        "--as",
        "bot",
        "--jq",
        jq,
    ]
    if args.timeout:
        cmd.extend(["--timeout", args.timeout])
    if args.max_events:
        cmd.extend(["--max-events", str(args.max_events)])

    script_dir = Path(__file__).resolve().parent
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
    )
    assert process.stdout is not None
    assert process.stderr is not None

    print(f"watching chat {args.chat_id}", flush=True)
    for line in process.stdout:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
            process_event(event, args, script_dir)
        except Exception as exc:
            print(f"[error] {exc}", file=sys.stderr, flush=True)
            try:
                send_markdown(args.chat_id, f"考勤核对自动处理失败：{exc}")
            except Exception:
                pass

    return process.wait()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chat-id", required=True)
    parser.add_argument("--work-dir", type=Path, default=Path.cwd() / "feishu-attendance-watch")
    parser.add_argument("--trigger", default=DEFAULT_TRIGGER)
    parser.add_argument("--timeout", default="")
    parser.add_argument("--max-events", type=int, default=0)
    args = parser.parse_args()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    return consume_events(args)


if __name__ == "__main__":
    raise SystemExit(main())
