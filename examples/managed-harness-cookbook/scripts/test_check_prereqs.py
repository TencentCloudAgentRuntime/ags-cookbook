from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote

import check_prereqs as checks


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.out, self.err = io.StringIO(), io.StringIO()
        for context in (redirect_stdout(self.out), redirect_stderr(self.err), patch.dict(os.environ, {}, clear=True)):
            context.__enter__()
            self.addCleanup(context.__exit__, None, None, None)


class CallerTests(PreflightTest):
    def test_role_format(self):
        prefix = "qcs::cam::uin/123:roleName/"
        self.assertEqual(checks.role_name(prefix + "AGS-test"), "AGS-test")
        for arn in ("", prefix, prefix + "x/y", prefix + "a b", prefix + "foo\n", prefix.replace("123", "ABC") + "x"):
            with self.subTest(arn=arn), self.assertRaisesRegex(RuntimeError, "AGR_ROLE_ARN"):
                checks.role_name(arn)

    def test_commands_by_scenario(self):
        common = ["harness list", "model-provider list", "tool list", "deployment list"]
        session = ["session space list"]
        market = ["harness tool list --type mcp", "credential provider list"]
        for scenario, extra in (("simple", []), ("connect", []), ("revisions", []), ("tool-market", market),
                                ("scaling-session", session), ("brain-hands", session + market)):
            with self.subTest(scenario=scenario), patch.object(checks, "agr", return_value={"Items": [{}, {}]}) as run:
                checks.check_caller(scenario, "region")
                expected = [(cmd + " --limit 1", "region") for cmd in common + extra]
                if scenario == "brain-hands":
                    expected.append(("apikey list", "ap-guangzhou"))
                    self.assertIn("ap-guangzhou: 2", self.out.getvalue())
                self.assertEqual([c.args for c in run.call_args_list], expected)

    def test_failed_probe_stops_and_suppresses_sensitive_output(self):
        os.environ["AGR_CLOUD_ENDPOINT"] = "example.test"
        for kind, code, hint in (("remote", "AuthFailure.UnauthorizedOperation", "README.md"),
                                 ("auth", "AUTH_FAILED", "README.md"), ("remote", "InternalError", "agr doctor")):
            reply = {"Status": "failed", "Failure": {"Kind": kind, "Code": code, "Hint": "private-token"}}
            result = subprocess.CompletedProcess([], 1, json.dumps(reply), "private-key")
            with patch.object(subprocess, "run", return_value=result) as run, self.assertRaises(RuntimeError) as ctx:
                checks.check_caller("brain-hands", "region")
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["agr", "harness", "list", "--limit", "1", "--region", "region",
                                                     "-o", "json", "--non-interactive", "--cloud-endpoint", "example.test"])
            for text in ("agr harness list", code, hint):
                self.assertIn(text, str(ctx.exception))
            self.assertNotIn("private", str(ctx.exception))


class CloudClientTests(PreflightTest):
    def test_signing_vector(self):
        # Expected signature calculated independently with OpenSSL dgst.
        req = checks.signed_request("cam", "GetRole", "", {"RoleName": "demo"}, ("id", "test-key", "test-token"),
                                    datetime.fromtimestamp(0, timezone.utc))
        headers = {k.lower(): v for k, v in req.header_items()}
        self.assertEqual(headers["authorization"], "TC3-HMAC-SHA256 Credential=id/1970-01-01/cam/tc3_request, "
                         "SignedHeaders=content-type;host, Signature=3ec10b0a3f294e34108e9f72bc0921a23dfa9bf2492f28b955ee486402ddddd3")
        self.assertEqual(req.full_url, "https://cam.tencentcloudapi.com/")
        self.assertEqual(req.data, b'{"RoleName":"demo"}')
        self.assertEqual(headers["x-tc-token"], "test-token")
        self.assertEqual(headers["x-tc-version"], "2019-01-16")
        self.assertEqual(headers["x-tc-region"], "")

    def test_transport_errors_do_not_leak_credentials(self):
        with patch.object(checks.request, "build_opener") as opener:
            opener.return_value.open.side_effect = OSError("private-key private-token")
            with self.assertRaisesRegex(RuntimeError, "DescribeSubnets") as ctx:
                checks.cloud_call("vpc", "DescribeSubnets", "region", {}, ("id", "private-key", "private-token"))
        self.assertNotIn("private", str(ctx.exception))

    def test_config_fallback_and_per_field_env_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text("[Auth]\nSecret_ID = 'id'\nsecret_key = \"key#1\" # comment\ntoken = 'token'\n"
                            "[other]\ntoken = 'wrong'\n")
            for parser in (checks.tomllib, None):
                with patch.object(checks, "tomllib", parser), patch.object(checks, "agr", return_value={
                        "Loaded": True, "ConfigFile": str(path)}), patch.dict(os.environ, {}, clear=True):
                    self.assertEqual(checks.credentials("r"), ("id", "key#1", "token"))
                    os.environ.update({"AGR_AUTH.SECRET_ID": "env-id", "TENCENTCLOUD_SECRET_ID": "shadowed",
                                       "TENCENTCLOUD_SECRET_KEY": "env-key"})
                    self.assertEqual(checks.credentials("r"), ("env-id", "env-key", "token"))
                    os.environ["AGR_AUTH.TOKEN"] = "env-token"
                    self.assertEqual(checks.credentials("r"), ("env-id", "env-key", "env-token"))

    def test_missing_credentials_clean_skip(self):
        os.environ.update({"AGR_ROLE_ARN": "qcs::cam::uin/1:roleName/test", "AGR_REGION": "region"})
        with patch.object(checks, "agr", return_value={"Loaded": False}), patch.object(checks, "cloud_call") as call:
            checks.main("simple")
            call.assert_not_called()
        self.assertIn("Warning: Missing", self.err.getvalue())


class RoleTests(PreflightTest):
    def setUp(self):
        super().setUp()
        self.trust = {"effect": "allow", "principal": {"service": ["ags.cloud.tencent.com"]}, "action": "name/sts:AssumeRole"}
        self.role = {"RoleInfo": {"RoleId": "42", "PolicyDocument": quote(json.dumps({"statement": [self.trust]}))}}
        self.policy = {"PolicyId": 4, "PolicyName": "custom"}
        self.attached = {"TotalNum": 1, "List": [self.policy]}

    def test_role_not_found(self):
        with self.assertRaisesRegex(RuntimeError, "does not exist"):
            checks.check_role(Mock(side_effect=checks.CloudError("GetRole", "ResourceNotFound.Role")), "test", "simple")

    def test_bad_trust(self):
        for field, value in (("principal", {"service": "other"}), ("effect", "deny"), ("action", ["sts:Other"])):
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, "must allow ags.cloud.tencent.com"):
                doc = {"statement": [{**self.trust, field: value}]}
                checks.check_role(Mock(return_value={"RoleInfo": {"PolicyDocument": json.dumps(doc)}}), "test", "simple")

    def test_no_policies(self):
        with self.assertRaisesRegex(RuntimeError, "no attached policies"):
            checks.check_role(Mock(side_effect=[self.role, {"TotalNum": 0, "List": []}]), "test", "simple")

    def test_known_policy_and_request_fields(self):
        for name in ("AdministratorAccess", "QcloudAccessForAGSRole"):
            self.policy["PolicyName"] = name
            run = Mock(side_effect=[self.role, self.attached])
            checks.check_role(run, "test", "brain-hands")
            self.assertEqual([c.args for c in run.call_args_list], [
                ("GetRole", {"RoleName": "test"}), ("ListAttachedRolePolicies", {"RoleId": "42", "Page": 1, "Rp": 200})])
        self.assertFalse(self.err.getvalue())

    def test_custom_policy_missing_actions(self):
        doc = {"statement": [{"effect": "allow", "action": ["ags:CreateSession", "ags:DescribeSession"]},
                             {"effect": "deny", "action": "*"}]}
        run = Mock(side_effect=[self.role, self.attached, {"PolicyDocument": json.dumps(doc)}])
        checks.check_role(run, "test", "brain-hands")
        run.assert_called_with("GetPolicy", {"PolicyId": 4})
        for missing in ("tokenhub:DescribeApiKey", "ags:DescribeRegistryRecord", "ags:GetRegistryRecordFileDownloadURL"):
            self.assertIn(missing, self.err.getvalue())
        self.assertNotIn("ags:CreateSession", self.err.getvalue())

    def test_string_principal_and_wildcard_actions(self):
        doc = {"statement": [{"principal": {"service": "ags.cloud.tencent.com"}, "effect": "allow", "action": ["sts:*"]}]}
        self.role["RoleInfo"]["PolicyDocument"] = json.dumps(doc)
        doc = {"statement": [{"effect": "allow", "action": ["ags:*", "name/tokenhub:*"]}]}
        checks.check_role(Mock(side_effect=[self.role, self.attached, {"PolicyDocument": json.dumps(doc)}]), "test", "brain-hands")
        self.assertFalse(self.err.getvalue())

    def test_permission_errors_warn(self):
        for index, action in enumerate(("GetRole", "ListAttachedRolePolicies", "GetPolicy")):
            with self.subTest(action=action):
                run = Mock(side_effect=[self.role, self.attached][:index] + [checks.CloudError(action, "UnauthorizedOperation")])
                checks.check_role(run, "test", "simple")
                self.assertIn(action, self.err.getvalue())


class NetworkTests(PreflightTest):
    def setUp(self):
        super().setUp()
        self.subnet = {"VpcId": "vpc", "AvailableIpAddressCount": 4}
        self.subnets = {"SubnetSet": [self.subnet]}
        self.group = {"SecurityGroupSet": [{}]}
        self.responses = [self.subnets, self.group, {"VpcLimitSet": [{"LimitType": "vpc-max-havips", "LimitValue": 6}]},
                          {"TotalCount": 1}]

    def check(self):
        call = Mock(side_effect=self.responses)
        checks.check_network(call, "region", "subnet", "sg")
        return [c.args for c in call.call_args_list]

    def test_subnet_missing(self):
        self.subnets["SubnetSet"] = []
        with self.assertRaisesRegex(RuntimeError, "Subnet subnet was not found in region"):
            self.check()

    def test_no_ips(self):
        self.subnet["AvailableIpAddressCount"] = 0
        with self.assertRaisesRegex(RuntimeError, "0 available IPs"):
            self.check()

    def test_group_missing(self):
        self.group["SecurityGroupSet"] = []
        with self.assertRaisesRegex(RuntimeError, "Security group sg was not found"):
            self.check()

    def test_full_quota_requires_override(self):
        self.responses[-1]["TotalCount"] = 6
        with self.assertRaisesRegex(RuntimeError, "ResourceInsufficient.HAVIPQuota"):
            self.check()
        os.environ["PREFLIGHT_ALLOW_FULL_HAVIP"] = "1"
        self.check()
        self.assertIn("Warning: VPC vpc has no available HAVIP", self.err.getvalue())

    def test_low_headroom(self):
        self.responses[-1]["TotalCount"] = 5
        self.check()
        self.assertIn("Warning: VPC vpc has low HAVIP headroom (5/6, available: 1)", self.err.getvalue())

    def test_quota_and_filters(self):
        self.assertEqual(self.check(), [
            ("DescribeSubnets", {"SubnetIds": ["subnet"]}), ("DescribeSecurityGroups", {"SecurityGroupIds": ["sg"]}),
            ("DescribeVpcLimits", {"LimitTypes": ["vpc-max-havips"]}),
            ("DescribeHaVips", {"Filters": [{"Name": "vpc-id", "Values": ["vpc"]}], "Offset": 0, "Limit": 1})])
        self.assertIn("VPC vpc (region): HAVIP 1/6 (available: 5), Subnet subnet available IPs: 4", self.out.getvalue())
        self.assertFalse(self.err.getvalue())

    def test_unauthorized_reads(self):
        for i, action in enumerate(("DescribeSubnets", "DescribeSecurityGroups", "DescribeVpcLimits", "DescribeHaVips")):
            with self.subTest(action=action):
                orig = self.responses[i]
                self.responses[i] = checks.CloudError(action, "UnauthorizedOperation")
                calls = self.check()
                self.assertEqual(len(calls), 1 if i == 0 else 4)
                self.assertIn("Warning:", self.err.getvalue())
                self.responses[i] = orig
