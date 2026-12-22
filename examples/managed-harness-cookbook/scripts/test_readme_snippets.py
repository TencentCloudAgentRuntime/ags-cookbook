import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent


class RevisionProbeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bin = Path(directory.name)
        (self.bin / "python3").symlink_to(sys.executable)
        agr = self.bin / "agr"
        agr.write_text("""#!/bin/sh
case "$1 $2" in
  "harness prompt") echo "$PROMPT_RESULT" ;;
  "instance list") echo "$LIST_RESULT"; exit "$LIST_EXIT" ;;
  *) exit 2 ;;
esac
""")
        agr.chmod(0o700)

    def test_probe_revision(self):
        prompt = json.dumps({"Status": "succeeded", "Data": {
            "StopReason": "end_turn", "Reply": "AGR_COOKBOOK_REV1"}})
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
                                         ("invalid", prompt, "bad JSON")):
                with self.subTest(readme=name, step=step):
                    env = dict(os.environ, PATH=str(self.bin), AGR_REGION="region", HARNESS_ID="hns",
                               HARNESS_TOOL_ID="tool", PROMPT_RESULT=reply, LIST_RESULT=listing,
                               LIST_EXIT="1" if step == "list-exit" else "0")
                    result = subprocess.run(["/bin/bash", "-c", block], env=env,
                                            text=True, capture_output=True)
                    if step == "success":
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
