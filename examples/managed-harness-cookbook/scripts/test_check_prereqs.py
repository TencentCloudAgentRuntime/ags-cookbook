from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import http.client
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


DEFAULT_CONFIG = {"Values": {"cloud_endpoint": {"Value": "ags.tencentcloudapi.com"}}}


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

    def test_role_rejects_example_account_even_with_real_role_name(self):
        with self.assertRaisesRegex(RuntimeError, "UIN"):
            checks.role_name("qcs::cam::uin/100000000001:roleName/AGS-test")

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

    def test_invalid_json_reports_required_cli_and_preview_setting(self):
        result = subprocess.CompletedProcess([], 1, "invalid JSON")
        with patch.object(subprocess, "run", return_value=result), self.assertRaises(RuntimeError) as ctx:
            checks.agr("harness list", "region")
        self.assertIn("Check agr v0.9.0+ with AGR_UNSTABLE_PREVIEW=1", str(ctx.exception))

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
        self.assertIn("PREFLIGHT_SKIP_CLOUD_CHECKS=1", str(ctx.exception))

    def test_incomplete_read_wrapped_without_traceback(self):
        with patch.object(checks.request, "build_opener") as opener:
            opener.return_value.open.side_effect = http.client.IncompleteRead(b"partial")
            with self.assertRaisesRegex(RuntimeError, "GetRole: could not read Tencent Cloud response") as ctx:
                checks.cloud_call("cam", "GetRole", "", {}, ("id", "key", ""))
        self.assertNotIn("Traceback", str(ctx.exception))
        self.assertNotIn("IncompleteRead", str(ctx.exception))

    def test_no_redirect_returns_none(self):
        self.assertIsNone(checks.NoRedirect().redirect_request(Mock(), Mock(), Mock(), Mock()))

    def test_error_code_sanitizes_invalid_and_secret_strings(self):
        self.assertEqual(checks.error_code("AuthFailure.SignatureExpire"), "AuthFailure.SignatureExpire")
        for value in ("", "x" * 161, "bad space", "SecretId=AKIA123", None, 42):
            self.assertEqual(checks.error_code(value), "UNKNOWN")

    def test_config_fallback_and_per_field_env_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text("[Auth]\nSecret_ID = 'id'\nsecret_key = \"key#1\" # comment\ntoken = 'token'\n"
                            "[other]\ntoken = 'wrong'\n")
            for parser in (checks.tomllib, None):
                config = {"Loaded": True, "ConfigFile": str(path)}
                with patch.object(checks, "tomllib", parser), patch.dict(os.environ, {}, clear=True):
                    self.assertEqual(checks.credentials(config), ("id", "key#1", "token"))
                    os.environ.update({"TENCENTCLOUD_SECRET_ID": "env-id", "TENCENTCLOUD_SECRET_KEY": "env-key"})
                    self.assertEqual(checks.credentials(config), ("env-id", "env-key", "token"))
                    os.environ["TENCENTCLOUD_TOKEN"] = "env-token"
                    self.assertEqual(checks.credentials(config), ("env-id", "env-key", "env-token"))

    def test_missing_credentials_clean_skip(self):
        os.environ.update({"AGR_ROLE_ARN": "qcs::cam::uin/1:roleName/test", "AGR_REGION": "region"})
        with patch.object(checks, "agr", return_value=DEFAULT_CONFIG), patch.object(checks, "cloud_call") as call:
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

    def test_action_patterns_match_case_and_service(self):
        for pattern in ("name/ags:Describe*", "ags:Describe*", "ags:*", "*"):
            with self.subTest(pattern=pattern):
                self.assertTrue(checks.covers({"action": ["sts:*", pattern]}, "ags:DescribeSession"))
        self.assertTrue(checks.covers({"action": "name/sts:Assume*"}, "sts:AssumeRole"))
        for pattern in ("name/ags:describe*", "name/ags:Create*", "sts:Describe*"):
            self.assertFalse(checks.covers({"action": pattern}, "ags:DescribeSession"))

    def test_malformed_trust_policy_is_reported_cleanly(self):
        for doc in ("{bad json", None, {}, {"statement": [None]}, {"statement": None}):
            with self.subTest(doc=doc), self.assertRaisesRegex(RuntimeError, "trust policy"):
                checks.check_role(Mock(return_value={"RoleInfo": {"PolicyDocument": doc}}), "test", "simple")

    def test_bad_trust(self):
        for field, value in (("principal", None), ("principal", "*"), ("principal", {"service": "other"}),
                             ("effect", "deny"), ("action", ["sts:Other"])):
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, "must allow ags.cloud.tencent.com"):
                doc = {"statement": [{**self.trust, field: value}]}
                checks.check_role(Mock(return_value={"RoleInfo": {"PolicyDocument": json.dumps(doc)}}), "test", "simple")

    def test_no_policies(self):
        with self.assertRaisesRegex(RuntimeError, "no attached policies"):
            checks.check_role(Mock(side_effect=[self.role, {"TotalNum": 0, "List": []}]), "test", "simple")

    def test_administrator_access_shortcut_skips_get_policy(self):
        self.policy["PolicyName"] = "AdministratorAccess"
        run = Mock(side_effect=[self.role, self.attached])
        checks.check_role(run, "test", "brain-hands")
        self.assertEqual([c.args for c in run.call_args_list], [
            ("GetRole", {"RoleName": "test"}), ("ListAttachedRolePolicies", {"RoleId": "42", "Page": 1, "Rp": 200})])
        self.assertFalse(self.err.getvalue())

    def test_non_admin_policy_name_requires_get_policy(self):
        self.policy["PolicyName"] = "QcloudAccessForAGSRole"
        doc = {"statement": [{"effect": "allow", "action": ["tokenhub:DescribeApiKey", "ags:*"]}]}
        run = Mock(side_effect=[self.role, self.attached, {"PolicyDocument": json.dumps(doc)}])
        checks.check_role(run, "test", "simple")
        run.assert_any_call("GetPolicy", {"PolicyId": 4})

    def test_list_attached_policies_paginates(self):
        page1 = {"TotalNum": 3, "List": [{"PolicyId": 1, "PolicyName": "p1"}]}
        page2 = {"TotalNum": 3, "List": [{"PolicyId": 2, "PolicyName": "p2"}, {"PolicyId": 3, "PolicyName": "p3"}]}
        doc = {"PolicyDocument": json.dumps({"statement": [{"effect": "allow", "action": ["tokenhub:DescribeApiKey"]}]})}
        run = Mock(side_effect=[self.role, page1, page2, doc, doc, doc])
        checks.check_role(run, "test", "simple")
        pages = [c.args for c in run.call_args_list if c.args[0] == "ListAttachedRolePolicies"]
        self.assertEqual(pages, [
            ("ListAttachedRolePolicies", {"RoleId": "42", "Page": 1, "Rp": 200}),
            ("ListAttachedRolePolicies", {"RoleId": "42", "Page": 2, "Rp": 200})])

    def test_session_scenarios_warn_missing_session_actions(self):
        policy_doc = {"PolicyDocument": json.dumps({"statement": [{"effect": "allow", "action": ["tokenhub:DescribeApiKey"]}]})}
        for scenario in ("scaling-session", "brain-hands"):
            with self.subTest(scenario=scenario):
                run = Mock(side_effect=[self.role, self.attached, policy_doc])
                checks.check_role(run, "test", scenario)
                err = self.err.getvalue()
                self.assertIn("ags:CreateSession", err)
                self.assertIn("ags:DescribeSession", err)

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
                self.assertIn("Caller lacks", self.err.getvalue())

    def test_auth_failure_signature_expire_suggests_credentials(self):
        run = Mock(side_effect=[checks.CloudError("GetRole", "AuthFailure.SignatureExpire")])
        checks.check_role(run, "test", "simple")
        err = self.err.getvalue()
        self.assertIn("AuthFailure.SignatureExpire", err)
        self.assertIn("credentials and system clock", err)
        self.assertNotIn("Caller lacks permission", err)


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
        self.responses[1] = checks.CloudError("DescribeSecurityGroups", "ResourceNotFound")
        with self.assertRaisesRegex(RuntimeError, "Security group sg was not found"):
            self.check()

    def test_subnet_resource_not_found_and_malformed_ids(self):
        self.responses[0] = checks.CloudError("DescribeSubnets", "ResourceNotFound")
        with self.assertRaisesRegex(RuntimeError, "Subnet subnet was not found in region"):
            self.check()
        self.responses[0] = checks.CloudError("DescribeSubnets", "InvalidParameterValue.Malformed")
        with self.assertRaisesRegex(RuntimeError, "Subnet subnet was not found in region"):
            self.check()
        self.responses[0] = self.subnets
        self.responses[1] = checks.CloudError("DescribeSecurityGroups", "InvalidParameterValue.Malformed")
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


class MainWiringTests(PreflightTest):
    def setUp(self):
        super().setUp()
        os.environ.update({
            "AGR_ROLE_ARN": "qcs::cam::uin/1:roleName/test",
            "AGR_REGION": "ap-shanghai",
            "HARNESS_SUBNET_ID": "subnet-1",
            "HARNESS_SECURITY_GROUP_ID": "sg-1",
            "TENCENTCLOUD_SECRET_ID": "id",
            "TENCENTCLOUD_SECRET_KEY": "key",
        })

    def test_preflight_flags_require_strict_one(self):
        creds = ("id", "key", "")
        with patch.object(checks, "agr", return_value=DEFAULT_CONFIG), patch.object(checks, "credentials", return_value=creds), \
                patch.object(checks, "check_role") as role, patch.object(checks, "check_network") as net:
            for value in ("0", "true", "yes"):
                os.environ["PREFLIGHT_SKIP_CLOUD_CHECKS"] = value
                role.reset_mock()
                net.reset_mock()
                checks.main("simple")
                role.assert_called_once()
                net.assert_called_once()
            os.environ["PREFLIGHT_SKIP_CLOUD_CHECKS"] = "1"
            role.reset_mock()
            net.reset_mock()
            checks.main("simple")
            role.assert_not_called()
            net.assert_not_called()

    def test_direct_checks_sign_for_the_effective_cloud_hosts(self):
        for suffix in ("internal.tencentcloudapi.com", "intl.tencentcloudapi.com", "tencentcloudapi.com"):
            config = {"Values": {"cloud_endpoint": {"Value": "ags." + suffix}}}
            env = {}
            if suffix.startswith("internal."):
                env["AGR_CLOUD_ENDPOINT"] = "ags." + suffix
                config = DEFAULT_CONFIG
            with self.subTest(suffix=suffix), patch.dict(os.environ, env), patch.object(checks, "agr", return_value=config), \
                    patch.object(checks.request, "build_opener") as opener:
                # Denied reads stop each service after its first request.
                denied = b'{"Response":{"Error":{"Code":"UnauthorizedOperation"}}}'
                opener.return_value.open.side_effect = [io.BytesIO(denied), io.BytesIO(denied)]
                checks.main("simple")
                requests = [call.args[0] for call in opener.return_value.open.call_args_list]
                hosts = ["cam." + suffix, "vpc." + suffix]
                self.assertEqual([req.full_url for req in requests], [f"https://{host}/" for host in hosts])
                self.assertEqual([req.get_header("Host") for req in requests], hosts)

    def test_unknown_endpoint_skips_direct_checks_but_runs_agr_probes(self):
        for env, endpoint in (({"AGR_CLOUD_ENDPOINT": "proxy.test"}, "ags.tencentcloudapi.com"),
                              ({}, "fake-tencentcloudapi.com"), ({}, "ags.tencentcloudapi.com.proxy.test")):
            config = {"Values": {"cloud_endpoint": {"Value": endpoint}}}
            with self.subTest(env=env, endpoint=endpoint), patch.dict(os.environ, env), \
                    patch.object(checks, "agr", return_value=config) as agr, patch.object(checks, "cloud_call") as call:
                checks.main("simple")
                agr.assert_any_call("harness list --limit 1", "ap-shanghai")
                call.assert_not_called()
                self.assertIn("Skipping direct CAM and VPC checks", self.err.getvalue())

    def test_config_lookup_failure_never_defaults_to_public_cloud(self):
        with patch.object(checks, "check_caller"), patch.object(checks, "agr", side_effect=RuntimeError("invalid config")), \
                patch.object(checks, "cloud_call") as call:
            checks.main("simple")
        call.assert_not_called()
        self.assertIn("Skipping direct CAM and VPC checks", self.err.getvalue())

    def test_cam_and_vpc_region_wiring(self):
        regions = []

        def cloud_call(service, action, region, params, creds, suffix):
            regions.append((service, region))
            if service == "cam" and action == "GetRole":
                return {"RoleInfo": {"RoleId": "1", "PolicyDocument": json.dumps({"statement": [{
                    "effect": "allow", "principal": {"service": ["ags.cloud.tencent.com"]}, "action": "sts:AssumeRole"}]})}}
            if service == "cam" and action == "ListAttachedRolePolicies":
                return {"TotalNum": 1, "List": [{"PolicyId": 1, "PolicyName": "AdministratorAccess"}]}
            if service == "vpc" and action == "DescribeSubnets":
                return {"SubnetSet": [{"VpcId": "vpc", "AvailableIpAddressCount": 2}]}
            if service == "vpc" and action == "DescribeSecurityGroups":
                return {"SecurityGroupSet": [{}]}
            if service == "vpc" and action == "DescribeVpcLimits":
                return {"VpcLimitSet": [{"LimitType": "vpc-max-havips", "LimitValue": 5}]}
            if service == "vpc" and action == "DescribeHaVips":
                return {"TotalCount": 0}
            raise AssertionError((service, action))

        with patch.object(checks, "agr", return_value=DEFAULT_CONFIG), patch.object(checks, "cloud_call", side_effect=cloud_call):
            checks.main("simple")
        self.assertTrue(any(s == "cam" and r == "" for s, r in regions))
        self.assertTrue(any(s == "vpc" and r == "ap-shanghai" for s, r in regions))

    def test_preflight_allow_full_havip_strict_one(self):
        def full_quota_calls():
            return [
                {"SubnetSet": [{"VpcId": "vpc", "AvailableIpAddressCount": 2}]},
                {"SecurityGroupSet": [{}]},
                {"VpcLimitSet": [{"LimitType": "vpc-max-havips", "LimitValue": 1}]},
                {"TotalCount": 1},
            ]

        def run():
            self.err.truncate(0)
            self.err.seek(0)
            call = Mock(side_effect=full_quota_calls())
            checks.check_network(call, "region", "subnet", "sg")

        with self.assertRaises(RuntimeError):
            run()
        for value in ("0", "true"):
            os.environ["PREFLIGHT_ALLOW_FULL_HAVIP"] = value
            with self.assertRaises(RuntimeError):
                run()
        os.environ["PREFLIGHT_ALLOW_FULL_HAVIP"] = "1"
        run()
        self.assertIn("Warning: VPC vpc has no available HAVIP", self.err.getvalue())
