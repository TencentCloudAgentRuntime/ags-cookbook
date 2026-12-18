import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("preflight.sh")


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.bin = Path(self.directory.name)
        self.calls = self.bin / "calls"
        (self.bin / "python3").symlink_to(sys.executable)
        self.command("agr", 'printf "%s\\n" "$*" >> "$PREFLIGHT_CALLS"\n'
                     'if [ "$1 $2" = "$FAIL_PROBE" ]; then '
                     'echo \'{"Status":"failed","Failure":{"Code":"UnauthorizedOperation"}}\'; exit 4; fi\n'
                     'if [ "$1" = version ]; then echo \'{"Status":"succeeded","Data":{"Channel":"preview"}}\'; else echo \'{"Status":"succeeded"}\'; fi')
        (self.bin / "dirname").symlink_to(shutil.which("dirname"))
        self.command("curl")
        self.env = {**os.environ, "PATH": str(self.bin), "PREFLIGHT_SKIP_CLOUD_CHECKS": "1", "PREFLIGHT_CALLS": str(self.calls),
                    "AGR_REGION": "ap-chongqing", "AGR_ROLE_ARN": "qcs::cam::uin/100000000001:roleName/demo",
                    "HARNESS_SUBNET_ID": "subnet-demo", "HARNESS_SECURITY_GROUP_ID": "sg-demo",
                    "TOKENHUB_API_KEY_ID": "ak-demo", "HARNESS_NAME_SUFFIX": "demo"}

    def command(self, name, body="exit 0"):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o700)

    def run_preflight(self, scenario="connect"):
        return subprocess.run(["/bin/bash", str(SCRIPT), scenario], env=self.env, text=True, capture_output=True)

    def test_missing_node_and_npx_warns_and_still_runs_doctor(self):
        result = self.run_preflight()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("optional acpx", result.stderr)
        self.assertIn("doctor --region ap-chongqing -o text", self.calls.read_text())

    def test_old_node_warns_without_blocking_other_connections(self):
        self.command("node", "exit 1")
        self.command("npx")
        result = self.run_preflight()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Node.js 22.13", result.stderr)

    def test_supported_node_and_npx_need_no_warning(self):
        self.command("node")
        self.command("npx")
        result = self.run_preflight()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

    def test_missing_curl_still_blocks_connect(self):
        (self.bin / "curl").unlink()
        result = self.run_preflight()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing for connect: curl", result.stderr)
        self.assertNotIn("doctor", self.calls.read_text())

    def test_preview_without_web_stops_before_doctor(self):
        self.command("agr", 'if [ "$1" = version ]; then echo \'{"Status":"succeeded","Data":{"Channel":"preview"}}\'; fi\n'
                     'if [ "$1" = schema ]; then exit 1; fi\n'
                     'printf "%s\\n" "$*" >> "$PREFLIGHT_CALLS"')
        result = self.run_preflight()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("connect needs agr harness web", result.stderr)
        self.assertIn("v0.9.0-preview.1", result.stderr)
        self.assertNotIn("doctor", self.calls.read_text())

    def test_probe_failure_blocks_preflight_success(self):
        self.env["FAIL_PROBE"] = "tool list"
        result = self.run_preflight("simple")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("UnauthorizedOperation", result.stderr)
        self.assertNotIn("Preflight passed", result.stdout)
        self.assertNotIn("deployment list", self.calls.read_text())

    def test_invalid_role_fails_before_any_agr_call(self):
        self.env["AGR_ROLE_ARN"] = "malformed"
        result = self.run_preflight("simple")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("AGR_ROLE_ARN", result.stderr)
        self.assertFalse(self.calls.exists())

    def test_missing_required_value_still_blocks_connect(self):
        self.env.pop("AGR_ROLE_ARN")
        result = self.run_preflight()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("AGR_ROLE_ARN", result.stderr)
        self.assertFalse(self.calls.exists())

    def test_brain_hands_passes_with_valid_env_and_preview_cli(self):
        result = self.run_preflight("brain-hands")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn("Preflight passed: brain-hands (ap-chongqing).", result.stdout)
        calls = self.calls.read_text()
        self.assertLess(calls.index("doctor --region"), calls.index("harness list"))
        self.assertIn("apikey list --region ap-guangzhou", calls)
        for schema in ("session.space.create", "credential.provider.create", "credential.secret.set", "apikey.create"):
            self.assertIn(f"schema {schema} -o json", calls)
        self.assertIn("doctor --region ap-chongqing -o text", calls)

    def test_brain_hands_still_rejects_a_placeholder_suffix(self):
        self.env["HARNESS_NAME_SUFFIX"] = "your-name"
        result = self.run_preflight("brain-hands")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("HARNESS_NAME_SUFFIX", result.stderr)
        self.assertFalse(self.calls.exists())

    def test_rejects_invalid_harness_name_suffixes(self):
        for suffix in ("demo-", "demo.", "a..b", "demo.lock"):
            with self.subTest(suffix=suffix):
                self.env["HARNESS_NAME_SUFFIX"] = suffix
                result = self.run_preflight("simple")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("HARNESS_NAME_SUFFIX", result.stderr)
                self.assertFalse(self.calls.exists())

    def test_accepts_valid_harness_name_suffixes(self):
        for suffix in ("a", "demo", "ds-12.10"):
            with self.subTest(suffix=suffix):
                self.env["HARNESS_NAME_SUFFIX"] = suffix
                result = self.run_preflight("simple")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_brain_hands_stops_before_doctor_when_required_schema_missing(self):
        for schema in ("session.space.create", "credential.provider.create", "credential.secret.set", "apikey.create"):
            with self.subTest(schema=schema):
                if self.calls.exists():
                    self.calls.unlink()
                self.command(
                    "agr",
                    'if [ "$1" = version ]; then echo \'{"Status":"succeeded","Data":{"Channel":"preview"}}\'; fi\n'
                    f'if [ "$1" = schema ] && [ "$2" = "{schema}" ]; then exit 2; fi\n'
                    'printf "%s\\n" "$*" >> "$PREFLIGHT_CALLS"',
                )
                result = self.run_preflight("brain-hands")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"brain-hands needs agr {schema.replace('.', ' ')}", result.stderr)
                self.assertNotIn("doctor", self.calls.read_text())


if __name__ == "__main__":
    unittest.main()
