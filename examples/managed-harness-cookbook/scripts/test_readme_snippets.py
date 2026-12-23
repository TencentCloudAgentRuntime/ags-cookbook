import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent


class ReadmeSnippetTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bin = Path(directory.name)
        (self.bin / "python3").symlink_to(sys.executable)
        agr = self.bin / "agr"
        self.trace = self.bin / "calls"
        agr.write_text(r"""#!/bin/sh
printf '%s %s %s\n' "$1" "$2" "$3" >> "$TRACE"
case "$1 $2" in
  "harness prompt") printf '%s\n' "$PROMPT_RESULT"; exit "$PROMPT_EXIT" ;;
  "instance list") printf '%s' "$LIST_STDERR" >&2; printf '%s' "$LIST_RESULT"; exit "$LIST_EXIT" ;;
  "instance delete") printf '%s\n' "$DELETE_RESULT"; exit "$DELETE_EXIT" ;;
  *) exit 2 ;;
esac
""")
        agr.chmod(0o700)

    def run_block(self, block, **responses):
        self.trace.write_text("")
        env = dict(os.environ, PATH=str(self.bin), TRACE=str(self.trace), AGR_REGION="region",
                   HARNESS_ID="hns", HARNESS_TOOL_ID="tool", **responses)
        return subprocess.run(["/bin/bash", "-c", block], env=env, text=True, capture_output=True)

    def test_probe_revision(self):
        def response(reply):
            return json.dumps({"Status": "succeeded", "Data": {"StopReason": "end_turn", "Reply": reply}})

        prompt = response("AGR_COOKBOOK_REV1")
        newline = response("AGR_COOKBOOK_REV1\n")
        instances = json.dumps({"Status": "succeeded", "Data": {"Items": [
            {"Status": "PAUSED", "InstanceId": "old"},
            {"Status": "RUNNING", "InstanceId": "ins-123"}]}})
        failure = {"Code": "Denied", "Message": "Access denied", "Hint": "Check permissions"}
        failed = json.dumps({"Status": "failed", "Failure": failure})
        for name in ("README.md", "README_zh.md"):
            readme = (ROOT / "revisions" / name).read_text()
            block, = re.findall(r"^```bash\n(probe_revision\(\).*?)^```", readme, re.M | re.S)
            for step, reply, listing in (("success", prompt, instances), ("list", prompt, failed),
                                         ("list-exit", prompt, failed), ("prompt", failed, instances),
                                         ("newline", newline, instances), ("prompt-exit", failed, instances),
                                         ("invalid", prompt, "bad JSON")):
                with self.subTest(readme=name, step=step):
                    result = self.run_block(block, PROMPT_RESULT=reply, LIST_RESULT=listing,
                                            PROMPT_EXIT="1" if step == "prompt-exit" else "0",
                                            LIST_EXIT="1" if step == "list-exit" else "0")
                    if step in ("success", "newline"):
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout.strip(), "ins-123")
                    else:
                        self.assertEqual(result.returncode, 1)
                        self.assertEqual(result.stdout, "")
                        if step == "invalid":
                            self.assertIn("invalid JSON", result.stderr)
                        else:
                            for key, value in failure.items():
                                self.assertIn(f"Failure.{key}: {value}", result.stderr)

    def tool_market_blocks(self):
        for name in ("README.md", "README_zh.md"):
            readme = (ROOT / "tool-market" / name).read_text()
            block, = re.findall(r"^```bash\n(remove_old_instances\(\).*?)^```", readme, re.M | re.S)
            yield name, block

    def test_tool_market_rejects_foreign_or_missing_tool_id_before_any_delete(self):
        for name, block in self.tool_market_blocks():
            for extra in ({"ToolId": "sdt-foreign"}, {}):
                with self.subTest(readme=name, extra=extra):
                    listing = json.dumps({"Status": "succeeded", "Data": {"Items": [
                        {"ToolId": "tool", "Status": "RUNNING", "InstanceId": "owned"},
                        {"Status": "RUNNING", "InstanceId": "other", **extra}]}})
                    result = self.run_block(block, LIST_RESULT=listing, LIST_EXIT="0")
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("ToolId", result.stderr)
                    self.assertEqual(self.trace.read_text().splitlines(), ["instance list --tool-id"])

    def test_tool_market_invalid_json_preserves_cli_error(self):
        for name, block in self.tool_market_blocks():
            for output in ("", "invalid"):
                with self.subTest(readme=name, output=output):
                    result = self.run_block(block, LIST_RESULT=output, LIST_EXIT="1",
                                            LIST_STDERR="  connection failed  \n")
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("invalid JSON", result.stderr)
                    self.assertIn("connection failed", result.stderr.splitlines())
                    self.assertEqual(self.trace.read_text().splitlines(), ["instance list --tool-id"])

    def test_github_mcp_verification(self):
        instances = json.dumps({"Status": "succeeded", "Data": {"Items": [
            {"ToolId": "tool", "Status": "RUNNING", "InstanceId": "ins-1"},
            {"ToolId": "tool", "Status": "STOPPED", "InstanceId": "ins-2"},
            {"ToolId": "tool", "Status": "RUNNING", "InstanceId": "ins-3"}]}})
        failure = {"Code": "ACP_HTTP_ERROR", "Message": "HTTP 429", "Hint": "Retry later"}
        failed = json.dumps({"Status": "failed", "Failure": failure})
        expected = ["instance list --tool-id", "instance delete ins-1", "instance delete ins-3", "harness prompt hns"]
        for name, block in self.tool_market_blocks():
            for step in ("success", "list", "delete", "prompt", "exit-only", "missing", "incomplete", "stop"):
                with self.subTest(readme=name, step=step):
                    call = {"Title": "mcp__github__list_branches",
                            "Status": "failed" if step == "incomplete" else "completed"}
                    prompt = json.dumps({"Status": "succeeded", "Data": {
                        "Reply": "12", "StopReason": "cancelled" if step == "stop" else "end_turn",
                        "ToolCalls": [] if step == "missing" else [call]}})
                    result = self.run_block(
                        block, LIST_RESULT=failed if step == "list" else instances,
                        DELETE_RESULT=failed if step == "delete" else '{"Status":"succeeded"}',
                        PROMPT_RESULT=failed if step == "prompt" else prompt,
                        LIST_EXIT="1" if step == "list" else "0", DELETE_EXIT="1" if step == "delete" else "0",
                        PROMPT_EXIT="1" if step in ("prompt", "exit-only") else "0")
                    count = {"list": 1, "delete": 2}.get(step, len(expected))
                    self.assertEqual(self.trace.read_text().splitlines(), expected[:count])
                    if step == "success":
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout.strip(), "12")
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertEqual(result.stdout, "")
                        if step == "exit-only":
                            self.assertIn("Failure.Code: unavailable", result.stderr)
                        elif step in ("missing", "incomplete", "stop"):
                            self.assertIn("StopReason", result.stderr)
                            self.assertIn("ToolCalls", result.stderr)
                        else:
                            for key, value in failure.items():
                                self.assertIn(f"Failure.{key}: {value}", result.stderr)
