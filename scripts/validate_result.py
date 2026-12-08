#!/usr/bin/env python3
"""Classify an agy JSON envelope; a zero agy exit code alone is not success."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

EXIT_CODES = {
    "success": 0,
    "permission_denied": 10,
    "quota_exhausted": 11,
    "print_timeout": 12,
    "partial_error": 13,
    "error": 14,
    "invalid_result": 20,
}

RECOVERY = {
    "success": "验收业务内容，并核对只读任务的工作区状态。",
    "permission_denied": "只补任务所需的精确 allow 规则；不要放开 always-proceed。",
    "quota_exhausted": "保留 conversation_id，不要立即重试或扩大并发；配额恢复后续跑，或由用户决定是否换模型。",
    "print_timeout": "用同一 conversation_id 续跑并要求汇总；重新传 model、add-dir、settings 和 print-timeout。",
    "partial_error": "部分响应不是最终结果；按 error 恢复后用同一 conversation_id 续跑。",
    "error": "读取 error/stderr，修复参数、认证或服务错误；不要盲目重试。",
    "invalid_result": "确认结果文件是完整的 agy JSON 信封，并检查 stderr。",
}


def _has_output(result: dict[str, Any]) -> bool:
    response = result.get("response")
    response_present = response is not None and (
        not isinstance(response, str) or bool(response.strip())
    )
    return response_present or result.get("structured_output") is not None


def _denied_actions(result: dict[str, Any]) -> list[str]:
    actions = []
    for item in result.get("denied_actions") or []:
        if isinstance(item, dict):
            actions.append(str(item.get("action") or item.get("display_name") or "unknown"))
        else:
            actions.append(str(item))
    return actions


def classify(
    result: dict[str, Any], process_exit_code: int, stderr: str = ""
) -> dict[str, Any]:
    """Return a machine-readable acceptance decision without exposing the response."""
    error = result.get("error")
    error_text = f"{error or ''}\n{stderr}".lower()
    denied = _denied_actions(result)
    has_output = _has_output(result)
    status = result.get("status")

    if result.get("finished_reason") == "print_timeout" or "print timeout" in error_text:
        classification = "print_timeout"
        message = "agy reached its print timeout"
    elif (
        "resource_exhausted" in error_text
        or "quota reached" in error_text
        or "code 429" in error_text
    ):
        # Quota wins over denied_actions: this combination occurred in real runs,
        # and adding permissions cannot recover from an exhausted account quota.
        classification = "quota_exhausted"
        message = "agy account/model quota is exhausted"
    elif denied:
        classification = "permission_denied"
        message = "tool permissions were denied: " + ", ".join(denied)
    elif (
        process_exit_code == 0
        and status == "SUCCESS"
        and has_output
        and not error
    ):
        classification = "success"
        message = "clean result; business content still requires host review"
    elif has_output and (process_exit_code != 0 or status == "ERROR" or error):
        classification = "partial_error"
        message = "partial output exists, but the run failed"
    elif process_exit_code == 0 and status == "SUCCESS" and not has_output:
        classification = "error"
        message = "SUCCESS envelope has no response or structured_output"
    else:
        classification = "error"
        message = str(error or f"agy exited with code {process_exit_code}")

    return {
        "classification": classification,
        "usable": classification == "success",
        "has_output": has_output,
        "conversation_id": result.get("conversation_id"),
        "denied_actions": denied,
        "message": message,
        "recovery": RECOVERY[classification],
    }


def _emit(decision: dict[str, Any]) -> int:
    print(json.dumps(decision, ensure_ascii=False, sort_keys=True))
    return EXIT_CODES[decision["classification"]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result_json", help="agy --output-format json result file")
    parser.add_argument("--exit-code", type=int, required=True, help="agy process exit code")
    parser.add_argument("--stderr", help="optional agy stderr file")
    args = parser.parse_args(argv)

    try:
        result = json.loads(Path(args.result_json).read_text(encoding="utf-8"))
        if not isinstance(result, dict):
            raise ValueError("JSON root must be an object")
        stderr = (
            Path(args.stderr).read_text(encoding="utf-8") if args.stderr else ""
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return _emit(
            {
                "classification": "invalid_result",
                "usable": False,
                "has_output": False,
                "conversation_id": None,
                "denied_actions": [],
                "message": str(exc),
                "recovery": RECOVERY["invalid_result"],
            }
        )

    return _emit(classify(result, args.exit_code, stderr))


if __name__ == "__main__":
    sys.exit(main())
