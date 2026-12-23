import argparse
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

import resources


class ExecuteTests(unittest.TestCase):
    def test_preview_is_enabled_only_in_the_child_environment(self):
        for value in (None, "", "1", "t", "T", "true", "True", "TRUE"):
            env = {} if value is None else {"AGR_UNSTABLE_PREVIEW": value}
            with self.subTest(value=value), patch.dict(os.environ, env, clear=True), \
                    patch.object(resources.subprocess, "run") as run:
                run.return_value.stdout = "{}"
                resources.execute("region", ["harness", "list"])
                self.assertEqual(run.call_args.kwargs["env"]["AGR_UNSTABLE_PREVIEW"], "1")
                self.assertEqual(os.environ.get("AGR_UNSTABLE_PREVIEW"), value)

    def test_invalid_json_reports_required_cli_and_preview_setting(self):
        with patch.dict(os.environ, clear=True), patch.object(resources.subprocess, "run") as run:
            run.return_value.stdout = "invalid JSON"
            with self.assertRaises(RuntimeError) as ctx:
                resources.execute("region", ["harness", "list"])
            self.assertIn("check agr v0.9.0+ with AGR_UNSTABLE_PREVIEW=1", str(ctx.exception))

    def test_disabled_or_invalid_preview_stops_before_agr(self):
        for value in ("0", "false", "F", "tRuE", "bogus"):
            with self.subTest(value=value), patch.dict(os.environ, AGR_UNSTABLE_PREVIEW=value), \
                    patch.object(resources.subprocess, "run") as run:
                with self.assertRaisesRegex(RuntimeError, "Unset it or set AGR_UNSTABLE_PREVIEW=1"):
                    resources.execute("region", ["harness", "list"])
                run.assert_not_called()


class SettingsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "config.toml"
        path.write_text("[Auth]\nSecret_ID = 'file-id' # comment\n[other]\nsecret_id = 'wrong'\n")
        self.config = {"Loaded": True, "ConfigFile": str(path), "Values": {
            "cloud_endpoint": {"Value": "ags.tencentcloudapi.com"},
            "secret_id": {"Present": True, "Source": "config auth.secret_id"}}}
        for context in (patch.dict(os.environ, {"AGR_AUTH.SECRET_ID": "deprecated"}, clear=True),
                        patch.object(resources, "call", return_value=self.config)):
            context.start()
            self.addCleanup(context.stop)

    def test_config_id_without_tomllib(self):
        with patch.dict(sys.modules, {"tomllib": None}):
            sys.modules.pop("check_prereqs", None)  # Re-import without a cached tomllib.
            self.assertEqual(resources.current_settings("region")[1], "file-id")

    def test_config_show_selects_the_credential_source(self):
        os.environ["TENCENTCLOUD_SECRET_ID"] = "env-id"
        self.assertEqual(resources.current_settings("region")[1], "file-id")
        self.config["Auth"] = {"SecretIdSource": "TENCENTCLOUD_SECRET_ID"}
        self.assertEqual(resources.current_settings("region")[1], "env-id")
        self.config["Values"]["secret_id"]["Source"] = "TENCENTCLOUD_SECRET_ID"
        self.config["Auth"] = {"SecretIdSource": "config auth.secret_id"}
        self.assertEqual(resources.current_settings("region")[1], "file-id")

    def test_missing_reported_env_id_does_not_fall_back_to_other_credentials(self):
        self.config["Values"]["secret_id"]["Source"] = "TENCENTCLOUD_SECRET_ID"
        with self.assertRaisesRegex(RuntimeError, "credential ID"):
            resources.current_settings("region")


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.path = self.root / "simple.json"
        self.env = patch.dict(os.environ, AGR_REGION="ap-shanghai")
        self.env.start()
        self.addCleanup(self.env.stop)
        self.secret_id = "fixture-test-id"
        self.settings = patch.object(resources, "current_settings", return_value=("fixture.example.test", self.secret_id))
        self.settings.start()
        self.addCleanup(self.settings.stop)

    def bound_state(self, **values):
        return {"Region": "ap-shanghai", "CloudEndpoint": "fixture.example.test",
                "CredentialFingerprint": resources.credential_fingerprint(self.secret_id), **values}

    def create(self, kind, state):
        args = argparse.Namespace(resource=kind, flags=["--name", "my-demo"])
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            resources.create(args, self.path, state)

    def test_nonzero_exit_still_records_returned_id_and_reports_failure(self):
        reply = {"Status": "succeeded", "Data": {"ModelProvider": {"ModelProviderId": "mp-owned"}}}
        state = {}
        with patch.object(resources, "execute", return_value=(1, reply)):
            with self.assertRaises(RuntimeError):
                self.create("model-provider", state)
        self.assertEqual(json.loads(self.path.read_text())["ModelProviderId"], "mp-owned")

    def test_duplicate_create_stops_before_calling_agr(self):
        with patch.object(resources, "execute") as execute:
            with self.assertRaisesRegex(RuntimeError, "already recorded"):
                self.create("model-provider", self.bound_state(ModelProviderId="mp-owned"))
        execute.assert_not_called()

    def test_create_does_not_mix_endpoints_in_one_scenario(self):
        state = self.bound_state(CloudEndpoint="other.example.test", ModelProviderId="mp-owned")
        original = dict(state)
        with patch.object(resources, "execute") as execute, self.assertRaisesRegex(RuntimeError, "another endpoint"):
            self.create("harness", state)
        execute.assert_not_called()
        self.assertEqual(state, original)

    def test_create_does_not_mix_credentials_in_one_scenario(self):
        state = self.bound_state(ModelProviderId="mp-owned", CredentialFingerprint=resources.credential_fingerprint("other-id"))
        original = dict(state)
        with patch.object(resources, "execute") as execute, self.assertRaisesRegex(RuntimeError, "different Tencent Cloud credentials"):
            self.create("harness", state)
        execute.assert_not_called()
        self.assertEqual(state, original)

    def test_create_keeps_ids_from_legacy_state_even_if_marked_cleaned(self):
        state = {"Region": "ap-shanghai", "ModelProviderId": "mp-owned", "Cleaned": True}
        original = dict(state)
        with patch.object(resources, "execute") as execute, self.assertRaisesRegex(RuntimeError, "CloudEndpoint"):
            self.create("model-provider", state)
        execute.assert_not_called()
        self.assertEqual(state, original)

    def test_create_rejects_endpoint_and_config_overrides_before_api_calls(self):
        for flags in (["--cloud-endpoint", "other.example.test"], ["--cloud-endpoint=other.example.test"],
                      ["--config", "other.toml"], ["--config=other.toml"],
                      ["--secret-id", "other"], ["--secret-key=other"], ["--token", "other"]):
            with self.subTest(flags=flags), patch.object(resources, "execute") as execute:
                args = argparse.Namespace(resource="model-provider", flags=["--name", "my-demo", *flags])
                with self.assertRaisesRegex(RuntimeError, "configure the endpoint"):
                    resources.create(args, self.path, {})
                execute.assert_not_called()
                self.assertFalse(self.path.exists())

    def test_create_passes_flag_like_values_unchanged(self):
        for kind, flags in (
            ("harness", ["--system-prompt", "- helpful assistant"]),
            ("harness", ["--system-prompt", "--"]),
            ("session-space", ["--description", "- help"]),
            ("credential-provider", ["--description", "--help"]),
            ("credential-provider", ["--description", "--name"]),
            ("credential-provider", ["--description", "- help"]),
            ("credential-provider", ["-tharness"]),
        ):
            with self.subTest(flags=flags), patch.object(resources, "execute", side_effect=RuntimeError("lost")) as execute, \
                    redirect_stderr(io.StringIO()):
                args = argparse.Namespace(resource=kind, flags=[*flags, "--name", "demo"])
                with self.assertRaisesRegex(RuntimeError, "lost"):
                    resources.create(args, self.path, {})
                execute.assert_called_once_with("ap-shanghai", [*resources.RESOURCES[kind][0], "create", *args.flags])
                self.assertEqual(json.loads(self.path.read_text())["Pending"]["Name"], "demo")

    def test_harness_unknown_flags_do_not_hide_rejected_tokens_before_pending(self):
        for flags, pattern in (
            (["--description", "--"], "Do not pass '--'"),
            (["-n", "--"], "Do not pass '--'"),
            (["--unknown", "--dry-run"], "agr directly"),
            (["--no-publish", "--help"], "agr directly"),
            (["--description", "- help"], "agr directly"),
            (["-nh"], "agr directly"),
            (["-th"], "agr directly"),
        ):
            with self.subTest(flags=flags), patch.object(resources, "execute") as execute:
                args = argparse.Namespace(resource="harness", flags=flags)
                state = {}
                with self.assertRaisesRegex(RuntimeError, pattern):
                    resources.create(args, self.path, state)
                execute.assert_not_called()
                self.assertEqual(state, {})
                self.assertFalse(self.path.exists())

    def test_missing_create_value_is_rejected_before_pending(self):
        for kind, flag in (("model-provider", "--model"), ("harness", "--system-prompt"),
                           ("session-space", "--description"), ("credential-provider", "-n")):
            with self.subTest(kind=kind), patch.object(resources, "execute") as execute:
                args = argparse.Namespace(resource=kind, flags=[flag])
                with self.assertRaisesRegex(RuntimeError, f"{flag} requires a value"):
                    resources.create(args, self.path, {})
                execute.assert_not_called()
                self.assertFalse(self.path.exists())

    def test_non_creating_modes_are_rejected_before_pending(self):
        for flag in ("--generate-skeleton", "--generate-skeleton=input", "--help", "-h", "-hh", "-yh",
                     "--dry-run", "--jq", "--output=json", "-o", "-ojson", "--region"):
            with self.subTest(flag=flag), patch.object(resources, "execute") as execute:
                args = argparse.Namespace(resource="model-provider", flags=[flag])
                state = {}
                with self.assertRaisesRegex(RuntimeError, "agr directly"):
                    resources.create(args, self.path, state)
                execute.assert_not_called()
                self.assertEqual(state, {})
                self.assertFalse(self.path.exists())

    def test_main_rejects_double_dash_and_help_flags_before_pending(self):
        cases = (
            (["-hh"], "agr directly"),
            (["-yh"], "agr directly"),
            (["--", "-h"], "Do not pass '--'"),
            (["--"], "Do not pass '--'"),
            (["--name", "demo", "--", "-h"], "Do not pass '--'"),
            (["--name", "--", "-h"], "agr directly"),
            (["--wait", "-h"], "agr directly"),
            (["--debug", "--help"], "agr directly"),
            (["--no-color", "--generate-skeleton"], "agr directly"),
            (["--non-interactive", "-yh"], "agr directly"),
            (["-nharness", "-h"], "agr directly"),
            (["--name=demo", "-h"], "agr directly"),
        )
        for extra_flags, pattern in cases:
            with self.subTest(extra_flags=extra_flags), \
                    patch.object(resources, "ROOT", self.root), \
                    patch.object(sys, "argv", ["resources.py", "create", "simple", "model-provider", *extra_flags]), \
                    patch.object(resources, "execute") as execute:
                with self.assertRaisesRegex(RuntimeError, pattern):
                    resources.main()
                execute.assert_not_called()
                self.assertFalse((self.root / ".state/simple.json").exists())

    def test_unknown_result_records_all_name_spellings(self):
        for kind, flags in (
            ("harness", ["--name", "harness"]), ("harness", ["--name=harness"]),
            ("credential-provider", ["-n", "harness"]), ("credential-provider", ["-n=harness"]),
            ("credential-provider", ["-nharness"]),
        ):
            with self.subTest(flags=flags), patch.object(resources, "execute", side_effect=RuntimeError("lost")), \
                    redirect_stderr(io.StringIO()):
                args = argparse.Namespace(resource=kind, flags=flags)
                with self.assertRaisesRegex(RuntimeError, "lost"):
                    resources.create(args, self.path, {})
                self.assertEqual(json.loads(self.path.read_text())["Pending"]["Name"], "harness")

    def test_get_without_state_has_an_actionable_error(self):
        with patch.object(resources, "ROOT", self.root), patch.object(sys, "argv", ["resources.py", "get", "simple", "ToolId"]), patch.object(resources, "execute") as execute:
            with self.assertRaisesRegex(RuntimeError, "No saved ToolId"):
                resources.main()
        execute.assert_not_called()

    def test_failed_publish_retains_harness_and_bindings(self):
        replies = [(1, {"Status": "failed", "Failure": {"Code": "WAIT_FAILED", "Details": {"HarnessId": "hns-owned"}}}),
                   (0, {"Status": "succeeded", "Data": {"Harness": {"ResourceInfo": {"ToolId": "sdt-owned", "DeploymentId": "dpl-owned"}}}})]
        state = {}
        with patch.object(resources, "execute", side_effect=replies):
            with self.assertRaises(RuntimeError):
                self.create("harness", state)
        saved = json.loads(self.path.read_text())
        self.assertEqual((saved["HarnessId"], saved["ToolId"], saved["DeploymentId"]),
                         ("hns-owned", "sdt-owned", "dpl-owned"))
        self.assertNotIn("Pending", saved)

    def test_unknown_create_result_is_kept_and_not_reported_as_cleaned(self):
        state = {}
        with patch.object(resources, "execute", side_effect=RuntimeError("connection lost")):
            with self.assertRaises(RuntimeError):
                self.create("model-provider", state)
        self.assertEqual(state["Pending"]["Name"], "my-demo")
        args = argparse.Namespace(scenario="simple", yes=True, dry_run=False)
        with redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
            resources.cleanup(args, self.path, state)
        self.assertNotIn("Cleaned", state)

    def test_permission_error_is_not_treated_as_missing(self):
        reply = {"Status": "failed", "Failure": {"Code": "AuthFailure.UnauthorizedOperation", "Kind": "auth"}}
        with patch.object(resources, "execute", return_value=(1, reply)) as execute:
            with self.assertRaises(RuntimeError):
                resources.remove("ap-shanghai", ["tool", "delete", "sdt-owned"], ["tool", "get", "sdt-owned"])
        self.assertEqual(execute.call_count, 1)

    def test_new_not_found_code_skips_deletion(self):
        reply = {"Status": "failed", "Failure": {"Code": "NEW_RESOURCE_MISSING", "Kind": "not_found"}}
        with patch.object(resources, "execute", return_value=(1, reply)) as execute:
            resources.remove("ap-shanghai", ["tool", "delete", "sdt-owned"], ["tool", "get", "sdt-owned"])
        self.assertEqual(execute.call_count, 1)

    def test_cleanup_without_yes_fails_before_api_calls(self):
        args = argparse.Namespace(scenario="simple", yes=False, dry_run=False)
        with patch.object(resources, "execute") as execute, self.assertRaises(RuntimeError):
            resources.cleanup(args, self.path, {"Region": "ap-shanghai", "CloudEndpoint": "fixture.example.test", "HarnessId": "hns-owned"})
        execute.assert_not_called()

    def test_dry_run_only_reads_the_recorded_harness(self):
        args = argparse.Namespace(scenario="simple", yes=False, dry_run=True)
        reply = {"Status": "succeeded", "Data": {"Harness": {"ResourceInfo": {"ToolId": "sdt-owned"}}}}
        with patch.object(resources, "execute", return_value=(0, reply)) as execute, redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, self.bound_state(HarnessId="hns-owned"))
        self.assertEqual(execute.call_args.args, ("ap-shanghai", ["harness", "get", "hns-owned"]))
        self.assertEqual(execute.call_count, 1)

    def test_missing_tool_skips_instance_listing_and_delete(self):
        args = argparse.Namespace(scenario="simple", yes=True, dry_run=False)
        state = self.bound_state(ToolId="sdt-owned")
        gone = (1, {"Status": "failed", "Failure": {"Kind": "not_found"}})
        with patch.object(resources, "execute", return_value=gone) as execute, redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, state)
        execute.assert_called_once_with("ap-shanghai", ["tool", "get", "sdt-owned"])
        self.assertTrue(state["Cleaned"])

    def test_partial_delete_reports_cloud_warnings(self):
        reply = {"Status": "failed", "Failure": {"Code": "PARTIAL_DELETE_FAILED", "Message": "delete failed",
                                                "Hint": "inspect IDs"}, "Warnings": ["ResourceInUse", "still attached"]}
        with patch.object(resources, "execute", return_value=(1, reply)), self.assertRaises(RuntimeError) as ctx:
            resources.call("region", ["tool", "delete", "sdt-owned"])
        for text in ("PARTIAL_DELETE_FAILED", "delete failed", "inspect IDs", "ResourceInUse", "still attached"):
            self.assertIn(text, str(ctx.exception))

    def test_model_provider_delete_handles_null_code(self):
        reply = {"Status": "failed", "Failure": {"Code": None, "Message": "delete failed", "Hint": "retry"}}
        with patch.object(resources, "execute", side_effect=[(0, {"Status": "succeeded"}), (1, reply)]), \
                self.assertRaisesRegex(RuntimeError, "UNKNOWN.*delete failed.*retry"):
            resources.remove_model_provider("region", "mp-owned")

    def test_starting_failed_instance_is_not_treated_as_stopped(self):
        args = argparse.Namespace(scenario="simple", yes=True, dry_run=False)
        reply = {"Status": "succeeded", "Data": {"Items": [{"InstanceId": "instance-owned", "ToolId": "sdt-owned", "Status": "STARTING_FAILED"}]}}
        state = self.bound_state(ToolId="sdt-owned")
        with patch.object(resources, "execute", return_value=(0, reply)) as execute, redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "STARTING_FAILED"):
                resources.cleanup(args, self.path, state)
        self.assertEqual(execute.call_count, 2)
        self.assertNotIn("Cleaned", state)

    def test_cleanup_retries_stopping_failed_instance(self):
        args = argparse.Namespace(scenario="simple", yes=True, dry_run=False)
        state = self.bound_state(ToolId="sdt-owned")
        success = lambda data: (0, {"Status": "succeeded", "Data": data})
        failed = {"InstanceId": "ins-owned", "ToolId": "sdt-owned", "Status": "STOPPING_FAILED"}
        gone = (1, {"Status": "failed", "Failure": {"Kind": "not_found"}})
        replies = [success({}), success({"Items": [failed]}), success({}), success({"Items": []}), success({}), gone]
        with patch.object(resources, "execute", side_effect=replies) as execute, \
                patch.object(resources.time, "sleep"), redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, state)
        self.assertTrue(state["Cleaned"])
        self.assertEqual(execute.call_args_list[2].args, (
            "ap-shanghai", ["instance", "delete", "ins-owned", "--yes", "--wait", "--ignore-not-found"]
        ))

    def test_unrelated_instance_stops_cleanup_before_deletion(self):
        args = argparse.Namespace(scenario="simple", yes=True, dry_run=False)
        reply = {"Status": "succeeded", "Data": {"Items": [{"InstanceId": "instance-other", "ToolId": "sdt-other", "Status": "RUNNING"}]}}
        state = self.bound_state(ToolId="sdt-owned")
        with patch.object(resources, "execute", return_value=(0, reply)) as execute, redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "recorded ToolId"):
                resources.cleanup(args, self.path, state)
        self.assertEqual(execute.call_count, 2)
        self.assertNotIn("Cleaned", state)

    def test_empty_credential_provider_skips_secret_delete(self):
        args = argparse.Namespace(scenario="tool-market", yes=True, dry_run=False)
        state = self.bound_state(ProviderId="agc-owned")
        present = True
        calls = []

        def execute(region, command):
            nonlocal present
            calls.append(command)
            if command[:3] == ["credential", "secret", "list"]:
                return 0, {"Status": "succeeded", "Data": {"TotalCount": 0, "ManagedSecretSet": []}}
            self.assertNotEqual(command[:3], ["credential", "secret", "delete"])
            if command[:3] == ["credential", "provider", "delete"]:
                present = False
            if not present and command[:3] == ["credential", "provider", "get"]:
                return 1, {"Status": "failed", "Failure": {"Code": "PROVIDER_NOT_FOUND", "Kind": "not_found"}}
            return 0, {"Status": "succeeded", "Data": {}}

        with patch.object(resources, "execute", side_effect=execute), redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, state)
        self.assertTrue(state["Cleaned"])
        self.assertIn(["credential", "provider", "update", "agc-owned", "--status", "DISABLED"], calls)

    def test_cleanup_is_scoped_ordered_and_repeatable(self):
        state = self.bound_state(HarnessId="hns-owned", ToolId="sdt-owned", DeploymentId="dpl-owned",
                                 ModelProviderId="mp-owned", SpaceId="space-owned", ProviderId="agc-owned")
        existing = {"harness", "deployment", "tool", "model-provider", "space", "credential-provider"}
        sessions = {"session-one", "session-two"}
        calls = []
        instance = "PAUSING"
        provider_disabled = False

        def execute(region, args):
            nonlocal instance, provider_disabled
            self.assertEqual(region, "ap-shanghai")
            calls.append(args)
            success = lambda data: (0, {"Status": "succeeded", "Data": data})
            not_found = (1, {"Status": "failed", "Failure": {"Code": "ResourceNotFound", "Kind": "not_found"}})
            if args[:2] == ["instance", "list"]:
                self.assertEqual(args[2:], ["--tool-id", "sdt-owned", "--all"])
                current = instance
                if instance == "PAUSING":
                    instance = "PAUSED"
                return success({"Items": [{"InstanceId": "instance-owned", "ToolId": "sdt-owned", "Status": current}]})
            if args[:2] == ["instance", "delete"]:
                self.assertEqual(args[2], "instance-owned")
                self.assertIn("--ignore-not-found", args)
                instance = "STOPPED"
                return success({})
            if args[:2] == ["session", "list"]:
                self.assertIn("space-owned", args)
                self.assertIn("hns-owned", args)
                return success({"Sessions": [{"SessionId": item} for item in sorted(sessions)]})
            if args[:2] == ["session", "delete"]:
                sessions.remove(args[args.index("--session-id") + 1])
                return success({})
            if args[:2] == ["credential", "secret"]:
                self.assertIn("agc-owned", args)
                if args[2] == "list":
                    self.assertEqual(args[-4:], ["--user-ids", "harness-market", "--filter", "scope=github"])
                    return success({"TotalCount": 1, "ManagedSecretSet": [{"Scope": "github"}]})
                self.assertEqual(args[-4:], ["--user-id", "harness-market", "--scope", "github"])
                return success({})
            if args[:2] == ["session", "space"]:
                kind, verb = "space", args[2]
            elif args[:2] == ["credential", "provider"]:
                kind, verb = "credential-provider", args[2]
            else:
                kind, verb = args[:2]
            if kind not in existing:
                if kind == "credential-provider":
                    return 1, {"Status": "failed", "Failure": {"Code": "PROVIDER_NOT_FOUND", "Kind": "not_found"}}
                return not_found
            if kind == "credential-provider" and verb == "update":
                self.assertEqual(args[-2:], ["--status", "DISABLED"])
                provider_disabled = True
                return success({})
            if verb == "delete":
                if kind == "credential-provider":
                    self.assertTrue(provider_disabled)
                existing.remove(kind)
                return success({})
            if kind == "harness":
                return success({"Harness": {"ResourceInfo": {"ToolId": "sdt-owned", "DeploymentId": "dpl-owned"}}})
            return success({})

        args = argparse.Namespace(scenario="simple", yes=True, dry_run=False)
        with patch.object(resources, "execute", side_effect=execute), patch.object(resources.time, "sleep"), redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, state)
            first_count = len(calls)
            resources.cleanup(args, self.path, state)
        self.assertTrue(state["Cleaned"])
        self.assertFalse(existing)
        self.assertFalse(sessions)
        self.assertFalse(any("delete" in call for call in calls[first_count:]))
        verbs = [call[:2] for call in calls]
        self.assertLess(verbs.index(["harness", "delete"]), verbs.index(["instance", "delete"]))
        self.assertLess(verbs.index(["tool", "get"]), verbs.index(["instance", "list"]))
        self.assertLess(verbs.index(["instance", "delete"]), verbs.index(["tool", "delete"]))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_first_create_rejection_removes_empty_state(self):
        for kind in ("auth", "usage"):
            reply = {"Status": "failed", "Failure": {"Code": "REJECTED", "Kind": kind,
                                                    "Message": "invalid input", "Hint": "check config"}}
            state = {}
            with self.subTest(kind=kind), patch.object(resources, "execute", return_value=(4, reply)):
                with self.assertRaisesRegex(RuntimeError, "REJECTED.*invalid input.*check config"):
                    self.create("model-provider", state)
                self.assertFalse(self.path.exists())
                self.assertEqual(state, {})

    def test_create_rejection_keeps_every_tracked_resource(self):
        reply = {"Status": "failed", "Failure": {"Code": "AUTH_FAILED", "Kind": "auth"}}
        for field in ("ModelProviderId", "HarnessId", "ToolId", "DeploymentId", "SpaceId", "ProviderId",
                      "CredentialProviderId", "CredentialSecrets"):
            state = self.bound_state(**{field: ["secret"] if field == "CredentialSecrets" else "owned"})
            original = dict(state)
            with self.subTest(field=field), patch.object(resources, "execute", return_value=(4, reply)):
                with self.assertRaisesRegex(RuntimeError, "AUTH_FAILED"):
                    self.create("harness" if field == "ModelProviderId" else "model-provider", state)
                self.assertEqual(json.loads(self.path.read_text()), original)

    def test_ambiguous_failure_preserves_pending_even_without_ids(self):
        reply = {"Status": "failed", "Failure": {"Code": "TIMEOUT", "Kind": "transport"}}
        with patch.object(resources, "execute", return_value=(1, reply)), self.assertRaisesRegex(RuntimeError, "TIMEOUT"):
            self.create("model-provider", {})
        self.assertEqual(json.loads(self.path.read_text())["Pending"]["Name"], "my-demo")

    def test_session_cleanup_sleeps_between_retries(self):
        args = argparse.Namespace(scenario="scaling-session", yes=True, dry_run=False)
        state = self.bound_state(HarnessId="hns-owned", SpaceId="space-owned")
        list_calls = 0
        space_exists = True
        not_found = (1, {"Status": "failed", "Failure": {"Code": "ResourceNotFound", "Kind": "not_found"}})

        def execute(region, command):
            nonlocal list_calls, space_exists
            if command[:2] == ["harness", "get"]:
                return not_found
            if command[:3] == ["session", "space", "get"]:
                return (0, {"Status": "succeeded", "Data": {}}) if space_exists else not_found
            if command[:3] == ["session", "space", "delete"]:
                space_exists = False
                return 0, {"Status": "succeeded", "Data": {}}
            if command[:2] == ["session", "list"]:
                list_calls += 1
                sessions = [{"SessionId": "sess-1"}] if list_calls <= 2 else []
                return 0, {"Status": "succeeded", "Data": {"Sessions": sessions}}
            if command[:2] == ["session", "delete"]:
                return 0, {"Status": "succeeded", "Data": {}}
            return 0, {"Status": "succeeded", "Data": {}}

        with patch.object(resources, "execute", side_effect=execute), \
                patch.object(resources.time, "sleep") as sleep, redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, state)
        self.assertTrue(state["Cleaned"])
        self.assertEqual(sleep.call_count, 2)

    def test_disabled_credential_provider_skips_redundant_disable_update(self):
        args = argparse.Namespace(scenario="tool-market", yes=True, dry_run=False)
        state = self.bound_state(ProviderId="agc-owned")
        present = True
        calls = []

        def execute(region, command):
            nonlocal present
            calls.append(command)
            if command[:3] == ["credential", "provider", "get"]:
                if not present:
                    return 1, {"Status": "failed", "Failure": {"Code": "PROVIDER_NOT_FOUND", "Kind": "not_found"}}
                return 0, {"Status": "succeeded", "Data": {"ProviderId": "agc-owned", "Status": "DISABLED"}}
            if command[:3] == ["credential", "secret", "list"]:
                return 0, {"Status": "succeeded", "Data": {"TotalCount": 0, "ManagedSecretSet": []}}
            if command[:3] == ["credential", "provider", "delete"]:
                present = False
                return 0, {"Status": "succeeded", "Data": {}}
            return 0, {"Status": "succeeded", "Data": {}}

        with patch.object(resources, "execute", side_effect=execute), redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, state)
        self.assertTrue(state["Cleaned"])
        self.assertFalse(any(call[:3] == ["credential", "provider", "update"] for call in calls))

    def test_brain_hands_cleanup_deletes_both_managed_secrets(self):
        args = argparse.Namespace(scenario="brain-hands", yes=True, dry_run=False)
        state = self.bound_state(ProviderId="agc-owned")
        secrets = {("brain-hands", "github"), ("brain-hands", "ags-code")}
        provider = {"status": "ENABLED"}
        calls = []

        def execute(region, command):
            calls.append(command)
            success = lambda data: (0, {"Status": "succeeded", "Data": data})
            not_found = (1, {"Status": "failed", "Failure": {"Code": "PROVIDER_NOT_FOUND", "Kind": "not_found"}})
            if command[:3] == ["credential", "provider", "get"]:
                if provider.get("deleted"):
                    return not_found
                return success({"ProviderId": "agc-owned", "Status": provider["status"]})
            if command[:3] == ["credential", "secret", "list"]:
                pair = (command[command.index("--user-ids") + 1], command[command.index("--filter") + 1].split("=", 1)[1])
                if pair not in secrets:
                    return success({"TotalCount": 0, "ManagedSecretSet": []})
                return success({"TotalCount": 1, "ManagedSecretSet": [{"UserId": pair[0], "Scope": pair[1]}]})
            if command[:3] == ["credential", "secret", "delete"]:
                secrets.discard((command[command.index("--user-id") + 1], command[command.index("--scope") + 1]))
                return success({})
            if command[:3] == ["credential", "provider", "update"]:
                provider["status"] = "DISABLED"
                return success({})
            if command[:3] == ["credential", "provider", "delete"]:
                provider["deleted"] = True
                return success({})
            return success({})

        with patch.object(resources, "execute", side_effect=execute), redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, state)
        self.assertTrue(state["Cleaned"])
        self.assertFalse(secrets)
        self.assertTrue(provider.get("deleted"))
        self.assertEqual(
            [(call[call.index("--user-ids") + 1], call[call.index("--filter") + 1])
             for call in calls if call[:3] == ["credential", "secret", "list"]],
            [("brain-hands", "scope=github"), ("brain-hands", "scope=ags-code")])
        self.assertEqual(
            [call for call in calls if call[:3] == ["credential", "secret", "delete"]],
            [["credential", "secret", "delete", "--credential-provider-id", "agc-owned",
              "--user-id", "brain-hands", "--scope", "github"],
             ["credential", "secret", "delete", "--credential-provider-id", "agc-owned",
              "--user-id", "brain-hands", "--scope", "ags-code"]])

    def test_brain_hands_cleanup_skips_absent_secrets_and_repeats(self):
        args = argparse.Namespace(scenario="brain-hands", yes=True, dry_run=False)
        state = self.bound_state(ProviderId="agc-owned")
        provider_exists = True
        calls = []

        def execute(region, command):
            nonlocal provider_exists
            calls.append(command)
            success = lambda data: (0, {"Status": "succeeded", "Data": data})
            not_found = (1, {"Status": "failed", "Failure": {"Code": "PROVIDER_NOT_FOUND", "Kind": "not_found"}})
            if not provider_exists:
                return not_found
            if command[:3] == ["credential", "secret", "list"]:
                return success({"TotalCount": 0, "ManagedSecretSet": []})
            if command[:3] == ["credential", "secret", "delete"]:
                self.fail("cleanup must not delete a secret that is already absent")
            if command[:3] == ["credential", "provider", "delete"]:
                provider_exists = False
                return success({})
            return success({})

        with patch.object(resources, "execute", side_effect=execute), redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, state)
            first_count = len(calls)
            resources.cleanup(args, self.path, state)
        self.assertTrue(state["Cleaned"])
        self.assertFalse(provider_exists)
        self.assertEqual(
            [(call[call.index("--user-ids") + 1], call[call.index("--filter") + 1])
             for call in calls if call[:3] == ["credential", "secret", "list"]],
            [("brain-hands", "scope=github"), ("brain-hands", "scope=ags-code")])
        self.assertIn(["credential", "provider", "update", "agc-owned", "--status", "DISABLED"], calls)
        self.assertFalse(any("delete" in call for call in calls[first_count:]))

    def test_model_provider_delete_retries_resource_in_use_then_succeeds(self):
        args = argparse.Namespace(scenario="simple", yes=True, dry_run=False)
        state = self.bound_state(ModelProviderId="mp-owned")
        delete_attempts = 0
        present = True

        def execute(region, command):
            nonlocal delete_attempts, present
            if command[:3] == ["model-provider", "get", "mp-owned"]:
                if present:
                    return 0, {"Status": "succeeded", "Data": {"ModelProvider": {"ModelProviderId": "mp-owned"}}}
                return 1, {"Status": "failed", "Failure": {"Kind": "not_found"}}
            if command[:3] == ["model-provider", "delete", "mp-owned"]:
                delete_attempts += 1
                if delete_attempts == 1:
                    return 1, {"Status": "failed", "Failure": {"Code": "ResourceInUse", "Hint": "still referenced"}}
                present = False
                return 0, {"Status": "succeeded", "Data": {}}
            return 0, {"Status": "succeeded", "Data": {}}

        with patch.object(resources, "execute", side_effect=execute), \
                patch.object(resources.time, "sleep") as sleep, redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, state)
        self.assertTrue(state["Cleaned"])
        self.assertEqual(delete_attempts, 2)
        sleep.assert_called_once_with(2)

    def test_model_provider_delete_resource_in_use_past_deadline_raises(self):
        args = argparse.Namespace(scenario="simple", yes=True, dry_run=False)
        state = self.bound_state(ModelProviderId="mp-owned")
        in_use = {"Status": "failed", "Failure": {"Code": "ResourceInUse.Quota", "Hint": "wait"}}

        def execute(region, command):
            if command[:3] == ["model-provider", "get", "mp-owned"]:
                return 0, {"Status": "succeeded", "Data": {"ModelProvider": {"ModelProviderId": "mp-owned"}}}
            if command[:3] == ["model-provider", "delete", "mp-owned"]:
                return 1, in_use
            return 0, {"Status": "succeeded", "Data": {}}

        deadline_values = iter([0.0, 100.0])
        with patch.object(resources, "execute", side_effect=execute), \
                patch.object(resources.time, "monotonic", side_effect=lambda: next(deadline_values)), \
                patch.object(resources.time, "sleep"), redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "ResourceInUse"):
                resources.cleanup(args, self.path, state)
        self.assertNotIn("Cleaned", state)

    def test_model_provider_delete_non_resource_in_use_fails_immediately(self):
        args = argparse.Namespace(scenario="simple", yes=True, dry_run=False)
        state = self.bound_state(ModelProviderId="mp-owned")

        def execute(region, command):
            if command[:3] == ["model-provider", "get", "mp-owned"]:
                return 0, {"Status": "succeeded", "Data": {"ModelProvider": {"ModelProviderId": "mp-owned"}}}
            if command[:3] == ["model-provider", "delete", "mp-owned"]:
                return 4, {"Status": "failed", "Failure": {"Code": "AuthFailure", "Hint": "denied"}}
            return 0, {"Status": "succeeded", "Data": {}}

        with patch.object(resources, "execute", side_effect=execute), \
                patch.object(resources.time, "sleep") as sleep, redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "AuthFailure"):
                resources.cleanup(args, self.path, state)
        sleep.assert_not_called()
        self.assertNotIn("Cleaned", state)

    def test_model_provider_delete_retries_suffixed_resource_in_use_then_succeeds(self):
        args = argparse.Namespace(scenario="simple", yes=True, dry_run=False)
        state = self.bound_state(ModelProviderId="mp-owned")
        delete_attempts = 0
        present = True

        def execute(region, command):
            nonlocal delete_attempts, present
            if command[:3] == ["model-provider", "get", "mp-owned"]:
                if present:
                    return 0, {"Status": "succeeded", "Data": {"ModelProvider": {"ModelProviderId": "mp-owned"}}}
                return 1, {"Status": "failed", "Failure": {"Kind": "not_found"}}
            if command[:3] == ["model-provider", "delete", "mp-owned"]:
                delete_attempts += 1
                if delete_attempts == 1:
                    return 1, {"Status": "failed", "Failure": {"Code": "ResourceInUse.HarnessReference", "Hint": "retry"}}
                present = False
                return 0, {"Status": "succeeded", "Data": {}}
            return 0, {"Status": "succeeded", "Data": {}}

        with patch.object(resources, "execute", side_effect=execute), \
                patch.object(resources.time, "sleep") as sleep, redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, state)
        self.assertTrue(state["Cleaned"])
        self.assertEqual(delete_attempts, 2)
        sleep.assert_called_once_with(2)

    def test_model_provider_delete_still_present_after_success_raises(self):
        args = argparse.Namespace(scenario="simple", yes=True, dry_run=False)
        state = self.bound_state(ModelProviderId="mp-owned")

        def execute(region, command):
            if command[:3] == ["model-provider", "get", "mp-owned"]:
                return 0, {"Status": "succeeded", "Data": {"ModelProvider": {"ModelProviderId": "mp-owned"}}}
            if command[:3] == ["model-provider", "delete", "mp-owned"]:
                return 0, {"Status": "succeeded", "Data": {}}
            return 0, {"Status": "succeeded", "Data": {}}

        with patch.object(resources, "execute", side_effect=execute), redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "Deletion has not completed"):
                resources.cleanup(args, self.path, state)
        self.assertNotIn("Cleaned", state)

    def test_brain_hands_cleanup_deletes_session_space_and_both_secrets(self):
        args = argparse.Namespace(scenario="brain-hands", yes=True, dry_run=False)
        state = self.bound_state(HarnessId="hns-owned", SpaceId="spc-owned", ProviderId="agc-owned")
        harness_present = True
        space_present = True
        sessions = [{"SessionId": "sess-1"}]
        secrets = {("brain-hands", "github"), ("brain-hands", "ags-code")}
        provider = {"status": "ENABLED", "deleted": False}
        calls = []

        def execute(region, command):
            nonlocal harness_present, space_present
            calls.append(command)
            success = lambda data: (0, {"Status": "succeeded", "Data": data})
            not_found = (1, {"Status": "failed", "Failure": {"Code": "NOT_FOUND", "Kind": "not_found"}})
            if command[:2] == ["harness", "get"]:
                return success({"Harness": {"ResourceInfo": {}}}) if harness_present else not_found
            if command[:2] == ["harness", "delete"]:
                harness_present = False
                return success({})
            if command[:3] == ["session", "space", "get"]:
                return success({"SessionSpace": {"SpaceId": "spc-owned"}}) if space_present else not_found
            if command[:2] == ["session", "list"]:
                return success({"Sessions": list(sessions)})
            if command[:2] == ["session", "delete"]:
                sid = command[command.index("--session-id") + 1]
                sessions[:] = [s for s in sessions if s["SessionId"] != sid]
                return success({})
            if command[:3] == ["session", "space", "delete"]:
                space_present = False
                return success({})
            if command[:3] == ["credential", "provider", "get"]:
                return not_found if provider["deleted"] else success({"ProviderId": "agc-owned", "Status": provider["status"]})
            if command[:3] == ["credential", "secret", "list"]:
                pair = (command[command.index("--user-ids") + 1], command[command.index("--filter") + 1].split("=", 1)[1])
                if pair not in secrets:
                    return success({"TotalCount": 0, "ManagedSecretSet": []})
                return success({"TotalCount": 1, "ManagedSecretSet": [{"UserId": pair[0], "Scope": pair[1]}]})
            if command[:3] == ["credential", "secret", "delete"]:
                secrets.discard((command[command.index("--user-id") + 1], command[command.index("--scope") + 1]))
                return success({})
            if command[:3] == ["credential", "provider", "update"]:
                provider["status"] = "DISABLED"
                return success({})
            if command[:3] == ["credential", "provider", "delete"]:
                provider["deleted"] = True
                return success({})
            return success({})

        with patch.object(resources, "execute", side_effect=execute), redirect_stdout(io.StringIO()):
            resources.cleanup(args, self.path, state)
        self.assertTrue(state["Cleaned"])
        self.assertFalse(harness_present)
        self.assertFalse(space_present)
        self.assertFalse(sessions)
        self.assertFalse(secrets)
        self.assertTrue(provider["deleted"])
        self.assertIn(["session", "delete", "--space-id", "spc-owned", "--user-id", "hns-owned", "--session-id", "sess-1"], calls)
        self.assertIn(["session", "space", "delete", "--space-id", "spc-owned"], calls)


if __name__ == "__main__":
    unittest.main()
