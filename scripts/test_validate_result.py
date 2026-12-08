#!/usr/bin/env python3
"""Boundary tests for validate_result; no agy credentials or network required."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import validate_result


class ValidateResultTests(unittest.TestCase):
    def test_clean_response_is_usable(self):
        decision = validate_result.classify(
            {"status": "SUCCESS", "response": "findings", "conversation_id": "c1"},
            0,
        )
        self.assertEqual(decision["classification"], "success")
        self.assertTrue(decision["usable"])
        self.assertEqual(decision["conversation_id"], "c1")

    def test_structured_output_counts_as_output(self):
        decision = validate_result.classify(
            {"status": "SUCCESS", "response": "", "structured_output": {"findings": []}},
            0,
        )
        self.assertEqual(decision["classification"], "success")

    def test_zero_exit_and_success_do_not_hide_permission_denial(self):
        decision = validate_result.classify(
            {
                "status": "SUCCESS",
                "response": "",
                "denied_actions": [{"action": "read_file"}],
            },
            0,
        )
        self.assertEqual(decision["classification"], "permission_denied")
        self.assertEqual(decision["denied_actions"], ["read_file"])
        self.assertFalse(decision["usable"])

    def test_quota_takes_precedence_over_denied_actions(self):
        decision = validate_result.classify(
            {
                "status": "ERROR",
                "response": "",
                "error": "Individual quota reached",
                "denied_actions": [{"action": "command"}],
            },
            3,
            "AGY_ERROR: RESOURCE_EXHAUSTED",
        )
        self.assertEqual(decision["classification"], "quota_exhausted")
        self.assertFalse(decision["usable"])

    def test_quota_with_partial_output_is_not_accepted(self):
        decision = validate_result.classify(
            {"status": "ERROR", "response": "progress only", "error": "quota reached"},
            3,
        )
        self.assertEqual(decision["classification"], "quota_exhausted")
        self.assertTrue(decision["has_output"])
        self.assertFalse(decision["usable"])

    def test_print_timeout_requires_conversation_resume(self):
        decision = validate_result.classify(
            {
                "status": "ERROR",
                "response": "partial",
                "finished_reason": "print_timeout",
                "conversation_id": "timeout-conversation",
            },
            3,
        )
        self.assertEqual(decision["classification"], "print_timeout")
        self.assertIn("timeout-conversation", decision["conversation_id"])

    def test_denied_actions_with_output_are_not_clean(self):
        decision = validate_result.classify(
            {
                "status": "SUCCESS",
                "response": "possible findings",
                "denied_actions": [{"action": "command"}],
            },
            0,
        )
        self.assertEqual(decision["classification"], "permission_denied")
        self.assertTrue(decision["has_output"])
        self.assertFalse(decision["usable"])

    def test_failed_run_with_output_is_partial(self):
        decision = validate_result.classify(
            {"status": "ERROR", "response": "partial", "error": "fatal"},
            3,
        )
        self.assertEqual(decision["classification"], "partial_error")

    def test_success_without_output_is_rejected(self):
        decision = validate_result.classify({"status": "SUCCESS", "response": ""}, 0)
        self.assertEqual(decision["classification"], "error")
        self.assertFalse(decision["usable"])

    def test_malformed_json_has_distinct_exit_code(self):
        with tempfile.TemporaryDirectory() as directory:
            result = Path(directory) / "result.json"
            result.write_text("not json", encoding="utf-8")
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                exit_code = validate_result.main([str(result), "--exit-code", "0"])
        self.assertEqual(exit_code, validate_result.EXIT_CODES["invalid_result"])
        self.assertEqual(
            json.loads(stdout.getvalue())["classification"], "invalid_result"
        )


if __name__ == "__main__":
    unittest.main()
