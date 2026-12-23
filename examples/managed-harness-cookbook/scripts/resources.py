#!/usr/bin/env python3
"""Run agr create commands, remember their IDs, and clean up one scenario."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
SCENARIOS = ("simple", "revisions", "connect", "tool-market", "scaling-session", "brain-hands")
CREDENTIAL_SECRETS = {
    "tool-market": (("harness-market", "github"),),
    "brain-hands": (("brain-hands", "github"), ("brain-hands", "ags-code")),
}
RESOURCES = {
    "model-provider": (["model-provider"], "ModelProvider", "ModelProviderId"),
    "harness": (["harness"], "Harness", "HarnessId"),
    "session-space": (["session", "space"], "SessionSpace", "SpaceId"),
    "credential-provider": (["credential", "provider"], None, "ProviderId"),
}
# Non-boolean create flags from agr v0.9.0 schema, plus the allowed global value flags.
COMMON_VALUE_FLAGS = {"--name", "--tags", "--debug-log", "--domain"}
VALUE_FLAGS = {
    "model-provider": COMMON_VALUE_FLAGS | {
        "--request", "--base-url", "--credential-provider-id", "--credential-user-id",
        "--credential-scope", "--tokenhub-api-key-id", "--model", "--models",
    },
    "harness": COMMON_VALUE_FLAGS | {
        "--engine", "--engine-version", "--system-prompt", "--mcp-servers", "--initialize-configuration",
        "--request", "--model", "--default-model", "--skill", "--plugin", "--session-space-id",
        "--mcp", "--mcp-header", "--mcp-credential", "--role-arn", "--subnet-id", "--security-group-id",
    },
    "session-space": COMMON_VALUE_FLAGS | {"--description", "--request"},
    "credential-provider": COMMON_VALUE_FLAGS | {"-n", "--type", "-t", "--description", "--provider-config"},
}
TRACKED_IDS = {field for _, _, field in RESOURCES.values()} | {
    "ToolId", "DeploymentId", "CredentialProviderId", "CredentialSecrets",
}
STOPPABLE_INSTANCES = ("RUNNING", "PAUSED", "STOPPING_FAILED", "PAUSE_FAILED", "RESUME_FAILED", "FORK_FAILED", "FAILED")


def missing(reply):
    return (reply.get("Failure") or {}).get("Kind") == "not_found"


def execute(region, args):
    env = dict(os.environ)
    preview = env.get("AGR_UNSTABLE_PREVIEW")
    if preview and preview not in ("1", "t", "T", "true", "True", "TRUE"):
        raise RuntimeError("Unsupported AGR_UNSTABLE_PREVIEW setting for this helper with agr v0.9.0+. "
                           "Unset it or set AGR_UNSTABLE_PREVIEW=1.")
    env["AGR_UNSTABLE_PREVIEW"] = "1"
    command = ["agr", *args, "--region", region, "-o", "json", "--non-interactive"]
    if endpoint := env.get("AGR_CLOUD_ENDPOINT"):
        command.extend(["--cloud-endpoint", endpoint])
    result = subprocess.run(command, env=env, text=True, stdout=subprocess.PIPE)
    try:
        reply = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise RuntimeError("agr did not return a JSON envelope; check agr v0.9.0+ with AGR_UNSTABLE_PREVIEW=1 and run agr doctor.") from None
    return result.returncode, reply


def failure_message(reply):
    failure = reply.get("Failure") or {}
    code = failure.get("Code") or "UNKNOWN"
    parts = [code, failure.get("Message"), failure.get("Hint")]
    if code == "PARTIAL_DELETE_FAILED":
        parts.extend(reply.get("Warnings") or [])
    return " ".join(str(part) for part in parts if part)


def call(region, args, allow_missing=False):
    code, reply = execute(region, args)
    if allow_missing and missing(reply):
        return None
    if code or reply.get("Status") != "succeeded":
        raise RuntimeError(f"agr failed: {failure_message(reply)}")
    return reply.get("Data") or {}


def config_secret_id(path):
    try:
        import tomllib
    except ImportError:  # Python 3.9 and 3.10
        from check_prereqs import config_auth
        return config_auth(path).get("secret_id")
    with Path(path).open("rb") as stream:
        config = tomllib.load(stream)
    auth = next(value for key, value in config.items() if key.lower() == "auth")
    return next(value for key, value in auth.items() if key.lower() == "secret_id")


def current_settings(region):
    data = call(region, ["config", "show"])
    values = data.get("Values", {})
    endpoint = values.get("cloud_endpoint", {}).get("Value")
    if not isinstance(endpoint, str) or not endpoint.strip():
        raise RuntimeError("agr config show returned no cloud_endpoint; check agr v0.9.0+ with AGR_UNSTABLE_PREVIEW=1.")
    auth = values.get("secret_id", {})
    source = (data.get("Auth") or {}).get("SecretIdSource") or auth.get("Source")
    if auth.get("Present") is False or not source:
        raise RuntimeError("Configure the original Tencent Cloud credentials with agr before managing resources.")
    secret_id = None
    if source in ("TENCENTCLOUD_SECRET_ID", "env"):
        secret_id = os.environ.get("TENCENTCLOUD_SECRET_ID")
    elif source in ("config auth.secret_id", "config") and data.get("Loaded"):
        try:
            secret_id = config_secret_id(data["ConfigFile"])
        except (AttributeError, KeyError, OSError, StopIteration, TypeError, ValueError):
            raise RuntimeError("Could not read the credential ID from agr's configuration file.") from None
    if not isinstance(secret_id, str) or not secret_id.strip():
        raise RuntimeError("Could not determine the active Tencent Cloud credential ID; verify your agr configuration.")
    return endpoint, secret_id


def recorded_endpoint(state):
    endpoint = state.get("CloudEndpoint")
    if not isinstance(endpoint, str) or not endpoint.strip():
        raise RuntimeError("No CloudEndpoint is recorded. Verify the original creation endpoint and add CloudEndpoint "
                           "to the state file before continuing; do not guess from the current CLI configuration.")
    return endpoint


def recorded_fingerprint(state):
    fingerprint = state.get("CredentialFingerprint")
    if not isinstance(fingerprint, str) or not fingerprint:
        raise RuntimeError("No CredentialFingerprint is recorded. Keep the state file and verify or clean up its IDs "
                           "manually with the original agr credentials before archiving the file.")
    return fingerprint


def credential_fingerprint(secret_id):
    return hashlib.sha256(secret_id.encode("utf-8")).hexdigest()


def require_recorded_credentials(region, state):
    fingerprint = recorded_fingerprint(state)
    _, secret_id = current_settings(region)
    if credential_fingerprint(secret_id) != fingerprint:
        raise RuntimeError("This scenario was created with different Tencent Cloud credentials. "
                           "Restore the original credential ID before continuing; the saved IDs are kept.")
    os.environ["TENCENTCLOUD_SECRET_ID"] = secret_id


def save(path, state):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        json.dump(state, stream, indent=2)
        stream.write("\n")
    os.replace(stream.name, path)


@contextmanager
def state_file(scenario):
    directory = ROOT / ".state"
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / f"{scenario}.json"
    with (directory / f"{scenario}.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"Another command is using {scenario}; wait for it to finish.") from None
        state = json.loads(path.read_text()) if path.exists() else {}
        yield path, state


def bindings(region, state, path):
    if not state.get("HarnessId"):
        return
    data = call(region, ["harness", "get", state["HarnessId"]], allow_missing=True)
    if data is not None:
        info = data["Harness"].get("ResourceInfo") or {}
        for key in ("ToolId", "DeploymentId"):
            if info.get(key):
                state[key] = info[key]
        save(path, state)


def validate_create_flags(resource, flags):
    value_flags = VALUE_FLAGS[resource]
    name = "<inspect agr list>"
    index = 0
    while index < len(flags):
        flag = flags[index]
        if flag == "--":
            raise RuntimeError("Do not pass '--' to the create helper; pass only flags supported by agr create.")
        key, separator, value = flag.partition("=")
        # An attached shorthand value (e.g. -nharness) can contain h.
        shorthand = key[:2] in value_flags
        short_help = key.startswith("-") and not key.startswith("--") and not shorthand and "h" in key
        if short_help or key.startswith("-o") or key in (
            "--dry-run", "--jq", "--output", "--region", "--cloud-endpoint", "--config",
            "--secret-id", "--secret-key", "--token", "--generate-skeleton", "--help",
        ):
            raise RuntimeError("Use agr directly for dry-run, skeletons or help. The helper supplies region, endpoint and JSON output; "
                               "configure the endpoint and credentials before creating resources.")
        if key in value_flags and not separator:
            if index + 1 >= len(flags):
                raise RuntimeError(f"{key} requires a value.")
            value = flags[index + 1]
            index += 2
        else:
            index += 1
        if key == "--name" or (key == "-n" and shorthand):
            name = value
        elif shorthand and flag.startswith("-n"):
            name = flag[2:]
    return name


def create(args, path, state):
    region = os.environ.get("AGR_REGION", "")
    if not region:
        raise RuntimeError("Load managed-harness-cookbook/.env before creating resources.")
    name = validate_create_flags(args.resource, args.flags)
    if state:
        recorded_endpoint(state)
        recorded_fingerprint(state)
    if state.get("Cleaned"):
        state.clear()
    if state.get("Region", region) != region:
        raise RuntimeError("This scenario already has resources in another region; clean it up first.")
    prefix, container, field = RESOURCES[args.resource]
    if state.get(field):
        raise RuntimeError(f"{field} is already recorded. Use get to continue, or cleanup before starting again.")
    if state.get("Pending"):
        raise RuntimeError("A create result is unknown. Inspect the recorded name before creating more resources.")
    endpoint, secret_id = current_settings(region)
    if state.get("CloudEndpoint", endpoint) != endpoint:
        raise RuntimeError("This scenario already has resources at another endpoint; clean it up before changing endpoints.")
    fingerprint = credential_fingerprint(secret_id)
    if state.get("CredentialFingerprint", fingerprint) != fingerprint:
        raise RuntimeError("This scenario already has resources created with different Tencent Cloud credentials.")
    state["Region"] = region
    state["CloudEndpoint"] = endpoint
    state["CredentialFingerprint"] = fingerprint
    os.environ["AGR_CLOUD_ENDPOINT"] = endpoint
    os.environ["TENCENTCLOUD_SECRET_ID"] = secret_id
    state["Pending"] = {"Resource": args.resource, "Name": name}
    save(path, state)
    print(f"Creating {args.resource} in {region}...", file=sys.stderr)
    code, reply = execute(region, [*prefix, "create", *args.flags])
    data = reply.get("Data") or {}
    resource = (data.get(container) or {}) if container else data
    resource_id = resource.get(field)
    if args.resource == "harness" and not resource_id:
        resource_id = ((reply.get("Failure") or {}).get("Details") or {}).get("HarnessId")
    if resource_id:
        state[field] = resource_id
        state.pop("Pending", None)
        save(path, state)
        if args.resource == "harness":
            bindings(region, state, path)
    if code or reply.get("Status") != "succeeded":
        failure = reply.get("Failure") or {}
        if failure.get("Kind") in ("usage", "auth") and not resource_id:
            state.pop("Pending", None)
            if any(state.get(key) for key in TRACKED_IDS):
                save(path, state)
            else:
                path.unlink()
                state.clear()
        raise RuntimeError(f"agr create failed: {failure_message(reply)}")
    if not resource_id:
        raise RuntimeError(f"Create returned no {field}; inspect agr {' '.join(prefix)} list before trying again.")
    print(f"Saved {field}: {resource_id} in {path}", file=sys.stderr)
    print(resource_id)


def remove(region, args, get_args):
    if call(region, get_args, allow_missing=True) is None:
        return
    delete_and_verify(region, args, get_args)


def delete_and_verify(region, args, get_args):
    call(region, args, allow_missing=True)
    if call(region, get_args, allow_missing=True) is not None:
        raise RuntimeError("Deletion has not completed; keep the state file and retry cleanup.")


def remove_model_provider(region, model_provider_id):
    if call(region, ["model-provider", "get", model_provider_id], allow_missing=True) is None:
        return
    deadline = time.monotonic() + 60
    while True:
        code, reply = execute(region, ["model-provider", "delete", model_provider_id, "--yes"])
        if missing(reply) or (not code and reply.get("Status") == "succeeded"):
            break
        failure = reply.get("Failure") or {}
        err_code = failure.get("Code") or ""
        if err_code == "ResourceInUse" or err_code.startswith("ResourceInUse."):
            if time.monotonic() < deadline:
                time.sleep(2)
                continue
        raise RuntimeError(f"agr failed: {failure_message(reply)}")
    if call(region, ["model-provider", "get", model_provider_id], allow_missing=True) is not None:
        raise RuntimeError("Deletion has not completed; keep the state file and retry cleanup.")


def cleanup(args, path, state):
    if not state:
        print(f"Nothing recorded for {args.scenario}.")
        return
    if not args.yes and not args.dry_run:
        raise RuntimeError("Use cleanup <scenario> --dry-run to inspect, or --yes to delete the recorded resources.")
    os.environ["AGR_CLOUD_ENDPOINT"] = recorded_endpoint(state)
    region = state["Region"]
    require_recorded_credentials(region, state)
    bindings(region, state, path)
    if args.dry_run:
        print(json.dumps(state, indent=2))
        return
    print(f"Cleaning {args.scenario} in {region}.", flush=True)
    if state.get("HarnessId"):
        h = state["HarnessId"]
        remove(region, ["harness", "delete", h, "--yes", "--wait"], ["harness", "get", h])
    if state.get("DeploymentId"):
        d = state["DeploymentId"]
        remove(region, ["deployment", "delete", d, "--wait"], ["deployment", "get", d])
    tool = state.get("ToolId")
    if tool and call(region, ["tool", "get", tool], allow_missing=True) is not None:
        deadline = time.monotonic() + 180
        while True:
            items = call(region, ["instance", "list", "--tool-id", tool, "--all"])["Items"]
            if any(item.get("ToolId") != tool for item in items):
                raise RuntimeError("Instance results do not match the recorded ToolId; cleanup stopped.")
            active = [item for item in items if item["Status"] != "STOPPED"]
            if not active:
                break
            for item in active:
                if item["Status"] in STOPPABLE_INSTANCES:
                    call(region, ["instance", "delete", item["InstanceId"], "--yes", "--wait", "--ignore-not-found"])
                elif item["Status"].endswith("_FAILED"):
                    raise RuntimeError(f"Instance {item['InstanceId']} is {item['Status']}; inspect it with agr instance get before retrying cleanup.")
            if time.monotonic() >= deadline:
                raise RuntimeError("Instances are still changing state; retry cleanup after they settle.")
            time.sleep(3)
        delete_and_verify(region, ["tool", "delete", tool, "--yes", "--wait"], ["tool", "get", tool])
    if state.get("ModelProviderId"):
        remove_model_provider(region, state["ModelProviderId"])
    if state.get("SpaceId"):
        space = state["SpaceId"]
        if call(region, ["session", "space", "get", "--space-id", space], allow_missing=True) is not None:
            if state.get("HarnessId"):
                deadline = time.monotonic() + 180
                while True:
                    sessions = call(region, ["session", "list", "--space-id", space,
                                             "--user-ids", state["HarnessId"]]).get("Sessions") or []
                    if not sessions:
                        break
                    for session in sessions:
                        call(region, ["session", "delete", "--space-id", space, "--user-id",
                                      state["HarnessId"], "--session-id", session["SessionId"]], allow_missing=True)
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Sessions are still present; retry cleanup after they settle.")
                    time.sleep(2)
            remove(region, ["session", "space", "delete", "--space-id", space],
                   ["session", "space", "get", "--space-id", space])
    if state.get("ProviderId"):
        provider = state["ProviderId"]
        provider_info = call(region, ["credential", "provider", "get", provider], allow_missing=True)
        if provider_info is not None:
            for user_id, scope in CREDENTIAL_SECRETS.get(args.scenario, (("harness-market", "github"),)):
                metadata = call(region, ["credential", "secret", "list", "--credential-provider-id", provider,
                                         "--user-ids", user_id, "--filter", f"scope={scope}"])
                if "TotalCount" not in metadata:
                    raise RuntimeError("Secret metadata is incomplete; keep the provider and retry cleanup.")
                if metadata["TotalCount"]:
                    call(region, ["credential", "secret", "delete", "--credential-provider-id", provider,
                                  "--user-id", user_id, "--scope", scope], allow_missing=True)
            if provider_info.get("Status") != "DISABLED":
                call(region, ["credential", "provider", "update", provider, "--status", "DISABLED"])
            remove(region, ["credential", "provider", "delete", provider], ["credential", "provider", "get", provider])
    if state.get("Pending"):
        pending = state["Pending"]
        raise RuntimeError(f"Create result unknown for {pending['Resource']} named {pending['Name']}. "
                           "Check agr list/get and clean it up manually before removing the state file.")
    state["Cleaned"] = True
    save(path, state)
    print("Cleanup complete; all recorded resources are absent.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog="Example: python3 scripts/resources.py cleanup simple --dry-run")
    sub = parser.add_subparsers(dest="command", required=True)
    examples = {
        "create": "Example: python3 scripts/resources.py create simple model-provider --name my-demo --tokenhub-api-key-id ak-example --model hy3",
        "get": "Example: python3 scripts/resources.py get simple HarnessId",
        "cleanup": "Example: python3 scripts/resources.py cleanup simple --dry-run",
    }
    for command in ("create", "get", "cleanup"):
        child = sub.add_parser(command, epilog=examples[command])
        child.add_argument("scenario", choices=SCENARIOS)
        if command == "create":
            # Include the resource in REMAINDER so argparse preserves a leading '--' in the flags.
            child.add_argument("create_args", nargs=argparse.REMAINDER, metavar="{" + ",".join(RESOURCES) + "} ...")
        elif command == "get":
            child.add_argument("field", choices=("HarnessId", "ModelProviderId", "ToolId", "DeploymentId", "SpaceId", "ProviderId"))
        else:
            mode = child.add_mutually_exclusive_group()
            mode.add_argument("--yes", action="store_true")
            mode.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.command == "create":
        if not args.create_args or args.create_args[0] not in RESOURCES:
            parser.error("Choose a resource: " + ", ".join(RESOURCES))
        args.resource, *args.flags = args.create_args
    with state_file(args.scenario) as (path, state):
        if args.command == "create":
            create(args, path, state)
        elif args.command == "cleanup":
            cleanup(args, path, state)
        else:
            if args.field in ("ToolId", "DeploymentId") and state.get("HarnessId") and not state.get(args.field) and not state.get("Cleaned"):
                os.environ["AGR_CLOUD_ENDPOINT"] = recorded_endpoint(state)
                require_recorded_credentials(state["Region"], state)
                bindings(state["Region"], state, path)
            if state.get("Cleaned") or not state.get(args.field):
                raise RuntimeError(f"No saved {args.field} for {args.scenario}; inspect the state file or create the resource first.")
            print(state[args.field])


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
