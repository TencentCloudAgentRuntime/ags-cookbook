"""Read-only managed harness permission and network preflight."""
from datetime import datetime, timezone
import fnmatch
import hashlib
import http.client
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib import error, parse, request

try:
    import tomllib
except ImportError:  # Python 3.9 and 3.10
    tomllib = None

SCENARIOS = ("simple", "revisions", "connect", "tool-market", "scaling-session", "brain-hands")
SESSION = ("scaling-session", "brain-hands")
MARKET = ("tool-market", "brain-hands")


def warn(message):
    print(f"Warning: {message}", file=sys.stderr)


def role_name(arn):
    if "uin/100000000001:" in arn:
        raise RuntimeError("Replace the example UIN in AGR_ROLE_ARN with your Tencent Cloud account UIN.")
    match = re.fullmatch(r"qcs::cam::uin/[0-9]+:roleName/([^/\s]+)", arn)
    if not match:
        raise RuntimeError("Set AGR_ROLE_ARN to qcs::cam::uin/<account-number>:roleName/<role-name>.")
    return match[1]


def auth_failure(code):
    return "AuthFailure" in code or "UnauthorizedOperation" in code


def error_code(value):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", value) else "UNKNOWN"


def agr(command, region):
    args = ["agr", *command.split(), "--region", region, "-o", "json", "--non-interactive"]
    if endpoint := os.environ.get("AGR_CLOUD_ENDPOINT"):
        args.extend(["--cloud-endpoint", endpoint])
    result = subprocess.run(args, capture_output=True)
    try:
        reply = json.loads(result.stdout)
    except (ValueError, UnicodeError):
        raise RuntimeError(f"agr {command} returned invalid JSON. Check agr v0.9.0+ with AGR_UNSTABLE_PREVIEW=1 and run agr doctor.") from None
    if result.returncode or reply.get("Status") != "succeeded":
        failure = reply.get("Failure") or {}
        code = error_code(failure.get("Code"))
        hint = "Verify the region and endpoint and run agr doctor."
        if failure.get("Kind") == "auth" or auth_failure(code):
            hint = "Check the CLI caller identity in the README.md CAM permissions reference."
        raise RuntimeError(f"agr {command}: {code}. {hint}")
    return reply.get("Data") or {}


def check_caller(scenario, region):
    commands = ["harness list", "model-provider list", "tool list", "deployment list"]
    if scenario in SESSION:
        commands.append("session space list")
    if scenario in MARKET:
        commands.extend(["harness tool list --type mcp", "credential provider list"])
    for command in commands:
        agr(command + " --limit 1", region)
    if scenario == "brain-hands":
        data = agr("apikey list", "ap-guangzhou")
        count = data.get("TotalCount")
        if count is None and isinstance(data.get("Items"), list):
            count = len(data["Items"])
        if type(count) is int:
            print(f"AGS API keys in ap-guangzhou: {count}")


def config_auth(path):
    content = Path(path).read_text(encoding="utf-8")
    if tomllib:
        config = tomllib.loads(content)
        return next(({k.lower(): v for k, v in table.items()} for name, table in config.items()
                     if name.lower() == "auth" and isinstance(table, dict)), {})
    # agr writes a flat [auth] table of quoted strings.
    auth = {}
    in_auth = False
    for line in content.splitlines():
        line = line.strip()
        if line.startswith("["):
            in_auth = bool(re.fullmatch(r"\[auth\]\s*(?:#.*)?", line, re.I))
        elif in_auth:
            match = re.fullmatch(r"""(secret_id|secret_key|token)\s*=\s*("(?:\\.|[^"\\])*"|'[^']*')\s*(?:#.*)?""",
                                 line, re.I)
            if match:
                raw = match[2]
                auth[match[1].lower()] = json.loads(raw) if raw.startswith('"') else raw[1:-1]
    return auth


def credentials(config):
    names = ("secret_id", "secret_key", "token")
    values = {k: os.getenv("TENCENTCLOUD_" + k.upper()) for k in names}
    if not all(values.values()) and config.get("Loaded") is True:
        try:
            auth = config_auth(config["ConfigFile"])
            for k in names:
                if not values[k] and isinstance(auth.get(k), str):
                    values[k] = auth[k]
        except (OSError, ValueError, KeyError, TypeError):
            warn("Could not read agr credential configuration. Verify CAM and VPC settings manually.")
            return None
    if not values["secret_id"] or not values["secret_key"]:
        warn("Missing Tencent Cloud credentials. Skipping direct CAM and VPC checks.")
        return None
    return tuple(values[k] for k in names)


def signed_request(service, action, region, params, creds, now, suffix="tencentcloudapi.com"):
    secret_id, secret_key, token = creds
    host = f"{service}.{suffix}"
    body = json.dumps(params, separators=(",", ":")).encode()
    content_type = "application/json"
    signed = "content-type;host"
    canonical = (f"POST\n/\n\ncontent-type:{content_type}\nhost:{host}\n\n{signed}\n"
                 + hashlib.sha256(body).hexdigest())
    date = now.strftime("%Y-%m-%d")
    timestamp = str(int(now.timestamp()))
    scope = f"{date}/{service}/tc3_request"
    algorithm = "TC3-HMAC-SHA256"
    to_sign = f"{algorithm}\n{timestamp}\n{scope}\n" + hashlib.sha256(canonical.encode()).hexdigest()
    key = ("TC3" + secret_key).encode()
    for part in (date, service, "tc3_request"):
        key = hmac.digest(key, part.encode(), "sha256")
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    headers = {"Content-Type": content_type, "Host": host, "X-TC-Action": action,
               "X-TC-Version": {"cam": "2019-01-16", "vpc": "2017-03-12"}[service],
               "X-TC-Timestamp": timestamp, "X-TC-Region": region,
               "Authorization": f"{algorithm} Credential={secret_id}/{scope}, SignedHeaders={signed}, Signature={signature}"}
    if token:
        headers["X-TC-Token"] = token
    return request.Request("https://" + host + "/", body, headers)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # Never forward signed headers or the session token to another host.


class CloudError(RuntimeError):
    def __init__(self, action, code):
        self.code = code
        super().__init__(f"{action}: {code}. Check the account, region and service configuration.")


def cloud_call(service, action, region, params, creds, suffix="tencentcloudapi.com"):
    req = signed_request(service, action, region, params, creds, datetime.now(timezone.utc), suffix)
    try:
        try:
            response = request.build_opener(NoRedirect).open(req, timeout=20)
        except error.HTTPError as exc:
            response = exc
        with response:
            data = json.load(response)["Response"]
            if "Error" in data:
                raise CloudError(action, error_code(data["Error"].get("Code")))
            if response.status != 200:
                raise CloudError(action, f"HTTP{response.status}")
            return data
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        raise RuntimeError(f"{action}: could not read Tencent Cloud response. Check network access and credentials. "
                           "Set PREFLIGHT_SKIP_CLOUD_CHECKS=1 to skip direct CAM and VPC checks.") from None


def optional_read(call, action, params, hint=None):
    try:
        return call(action, params)
    except CloudError as exc:
        if not auth_failure(exc.code):
            raise
        if "UnauthorizedOperation" in exc.code:
            warn(hint or f"Caller lacks permission for {action}. Verify this check manually.")
        else:
            warn(f"{action} failed with {exc.code}. Check Tencent Cloud credentials and system clock, or verify this check manually.")
        return None


def statements(document):
    if isinstance(document, str):
        if not document.lstrip().startswith("{"):
            document = parse.unquote(document)
        document = json.loads(document)
    return [s for s in document["statement"] if s.get("effect", "").lower() == "allow"]


def items(value):
    return [value] if isinstance(value, str) else value or []


def covers(statement, action):
    return any(fnmatch.fnmatchcase(action, pattern.removeprefix("name/"))
               for pattern in items(statement.get("action")) if isinstance(pattern, str))


def check_role(call, name, scenario):
    try:
        data = optional_read(call, "GetRole", {"RoleName": name},
                             "Caller lacks cam:GetRole permission; verify --role-arn manually against the CAM permission table.")
    except CloudError as exc:
        if "ResourceNotFound" in exc.code or exc.code == "InvalidParameter.RoleNotExist":
            raise RuntimeError(f'Runtime role "{name}" does not exist in this account.') from None
        raise
    if data is None:
        return
    try:
        role = data["RoleInfo"]
        trusted = any(isinstance(s.get("principal"), dict)
                      and "ags.cloud.tencent.com" in items(s["principal"].get("service"))
                      and covers(s, "sts:AssumeRole")
                      for s in statements(role["PolicyDocument"]))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise RuntimeError(f'Could not parse the trust policy for role "{name}". Verify it in CAM.') from None
    if not trusted:
        raise RuntimeError(f'Role "{name}" trust policy must allow ags.cloud.tencent.com to call sts:AssumeRole.')
    policies = []
    page = 1
    while True:
        data = optional_read(call, "ListAttachedRolePolicies", {"RoleId": role["RoleId"], "Page": page, "Rp": 200})
        if data is None:
            return
        batch = data.get("List") or []
        if not batch or data.get("TotalNum") == 0:
            if page == 1:
                raise RuntimeError(f'Role "{name}" has no attached policies; attach TokenHub/AGS permissions per README.md.')
            raise RuntimeError("CAM role policy list changed during preflight. Retry preflight.")
        policies.extend(batch)
        if len(policies) >= data["TotalNum"]:
            break
        page += 1
    if any(p["PolicyName"] == "AdministratorAccess" for p in policies):
        print(f'Role "{name}": recognized managed policy attached.')
        return
    missing = {"tokenhub:DescribeApiKey"}
    if scenario in MARKET:
        missing.update(("ags:DescribeRegistryRecord", "ags:GetRegistryRecordFileDownloadURL"))
    if scenario in SESSION:
        missing.update(("ags:CreateSession", "ags:DescribeSession"))
    readable = True
    for policy in policies:
        data = optional_read(call, "GetPolicy", {"PolicyId": policy["PolicyId"]})
        if data is None or not data.get("PolicyDocument"):
            readable = False
            continue
        try:
            allowed = statements(data["PolicyDocument"])
        except (ValueError, KeyError, TypeError, AttributeError):
            readable = False
            continue
        for statement in allowed:
            missing = {a for a in missing if not covers(statement, a)}
    if missing:
        reason = "missing actions" if readable else "could not confirm actions"
        warn(f'Role "{name}": {reason}: {", ".join(sorted(missing))}. Verify the attached policies in CAM.')


def check_network(call, region, subnet, group):
    subnet_hint = ("Caller lacks vpc:Describe* read permission; check subnet, security group, and VPC HAVIP "
                   "quota manually in the VPC console.")
    try:
        data = optional_read(call, "DescribeSubnets", {"SubnetIds": [subnet]}, subnet_hint)
    except CloudError as exc:
        if "ResourceNotFound" in exc.code or exc.code == "InvalidParameterValue.Malformed":
            raise RuntimeError(f"Subnet {subnet} was not found in {region}.") from None
        raise
    if data is None:
        return
    if not data["SubnetSet"]:
        raise RuntimeError(f"Subnet {subnet} was not found in {region}.")
    vpc = data["SubnetSet"][0]["VpcId"]
    ips = data["SubnetSet"][0]["AvailableIpAddressCount"]
    if ips < 1:
        raise RuntimeError(f"Subnet {subnet} has 0 available IPs.")
    try:
        groups = optional_read(call, "DescribeSecurityGroups", {"SecurityGroupIds": [group]})
    except CloudError as exc:
        if "ResourceNotFound" in exc.code or exc.code == "InvalidParameterValue.Malformed":
            raise RuntimeError(f"Security group {group} was not found in {region}.") from None
        raise
    if groups is not None and not groups["SecurityGroupSet"]:
        raise RuntimeError(f"Security group {group} was not found in {region}.")
    limits = optional_read(call, "DescribeVpcLimits", {"LimitTypes": ["vpc-max-havips"]})
    usage = optional_read(call, "DescribeHaVips", {"Filters": [{"Name": "vpc-id", "Values": [vpc]}], "Offset": 0, "Limit": 1})
    if limits is None or usage is None:
        return
    limit = next((v["LimitValue"] for v in limits["VpcLimitSet"] if v["LimitType"] == "vpc-max-havips"), None)
    if limit is None:
        raise RuntimeError("DescribeVpcLimits returned no vpc-max-havips limit. Check the VPC console.")
    used = usage["TotalCount"]
    available = max(0, limit - used)
    print(f"VPC {vpc} ({region}): HAVIP {used}/{limit} (available: {available}), Subnet {subnet} available IPs: {ips}")
    if available == 0:
        message = (f"VPC {vpc} has no available HAVIP quota ({used}/{limit}); creating a new VPC Sandbox Tool will fail "
                   "with ResourceInsufficient.HAVIPQuota. Switch to a VPC with free HAVIP quota, clean up unused Sandbox "
                   "Tools, or request a HAVIP quota increase (set PREFLIGHT_ALLOW_FULL_HAVIP=1 only if this VPC already has a reusable gateway).")
        if os.getenv("PREFLIGHT_ALLOW_FULL_HAVIP") != "1":
            raise RuntimeError(message)
        warn(message)
    elif available <= 2:
        warn(f"VPC {vpc} has low HAVIP headroom ({used}/{limit}, available: {available}).")


def main(scenario):
    name = role_name(os.environ.get("AGR_ROLE_ARN", ""))
    region = os.environ["AGR_REGION"]
    check_caller(scenario, region)
    if os.getenv("PREFLIGHT_SKIP_CLOUD_CHECKS") == "1":
        return
    try:
        config = agr("config show", region)
    except RuntimeError:
        warn("Could not read the effective agr configuration. Skipping direct CAM and VPC checks.")
        return
    endpoint = os.getenv("AGR_CLOUD_ENDPOINT") or config.get("Values", {}).get("cloud_endpoint", {}).get("Value", "")
    suffixes = ("internal.tencentcloudapi.com", "intl.tencentcloudapi.com", "tencentcloudapi.com")
    suffix = next((s for s in suffixes if isinstance(endpoint, str) and endpoint.lower().endswith("." + s)), None)
    if not suffix:
        warn("Custom or unknown AGR_CLOUD_ENDPOINT. Skipping direct CAM and VPC checks. Verify them manually.")
        return
    creds = credentials(config)
    if creds:
        check_role(lambda a, p: cloud_call("cam", a, "", p, creds, suffix), name, scenario)
        check_network(lambda a, p: cloud_call("vpc", a, region, p, creds, suffix), region,
                      os.environ["HARNESS_SUBNET_ID"], os.environ["HARNESS_SECURITY_GROUP_ID"])


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in (*SCENARIOS, "--validate-role-arn"):
        sys.exit("Choose a scenario: " + ", ".join(SCENARIOS))
    try:
        if sys.argv[1] == "--validate-role-arn":
            role_name(os.getenv("AGR_ROLE_ARN", ""))
        else:
            main(sys.argv[1])
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        # Parse and transport errors may include credentials or raw provider output.
        sys.exit("Invalid prerequisite configuration or service response. Check the environment and run agr doctor.")
