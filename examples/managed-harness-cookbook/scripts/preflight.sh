#!/usr/bin/env bash
set -euo pipefail

case "${1:-}" in
  simple|revisions|connect|tool-market|scaling-session|brain-hands) scenario="$1" ;;
  -h|--help)
    echo 'Usage: bash scripts/preflight.sh <scenario>'
    echo 'Example: make preflight SCENARIO=simple'
    exit 0 ;;
  *) echo 'Choose simple, revisions, connect, tool-market, scaling-session or brain-hands.' >&2; exit 2 ;;
esac

for command in agr python3; do
  command -v "$command" >/dev/null || { echo "Required command is missing: $command" >&2; exit 1; }
done
python3 "$(dirname "$0")/check_prereqs.py" --validate-role-arn
for variable in AGR_REGION AGR_ROLE_ARN HARNESS_SUBNET_ID HARNESS_SECURITY_GROUP_ID TOKENHUB_API_KEY_ID HARNESS_NAME_SUFFIX; do
  value="${!variable:-}"
  if [[ -z "$value" || "$value" == *replace-me* || "$value" == your-name ]]; then
    echo "Set $variable in managed-harness-cookbook/.env first." >&2
    exit 1
  fi
done
suffix_pattern='^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$'
[[ ${#HARNESS_NAME_SUFFIX} -le 32 && "$HARNESS_NAME_SUFFIX" =~ $suffix_pattern && "$HARNESS_NAME_SUFFIX" != *.lock ]] || {
  echo 'HARNESS_NAME_SUFFIX must be at most 32 characters and must not end in .lock. Use dot-separated segments of lowercase letters and digits with optional interior hyphens.' >&2; exit 1;
}

preview_hint='Install agr v0.9.0 or newer and run export AGR_UNSTABLE_PREVIEW=1 or set AGR_UNSTABLE_PREVIEW=1 in .env.'
if ! agr version -o json 2>/dev/null | python3 -c '
import json, sys
try:
    value = json.load(sys.stdin)
    preview = value.get("Status") == "succeeded" and value.get("Data").get("Channel") == "preview"
except (ValueError, AttributeError):
    preview = False
sys.exit(0 if preview else 1)
'; then
  echo "Could not confirm preview mode with agr version -o json. Check your agr configuration. $preview_hint" >&2
  exit 1
fi

schemas=(harness.create model-provider.create)
case "$scenario" in
  connect) schemas+=(harness.web) ;;
  scaling-session) schemas+=(session.space.create) ;;
  tool-market) schemas+=(credential.provider.create credential.secret.set) ;;
  brain-hands) schemas+=(session.space.create credential.provider.create credential.secret.set apikey.create) ;;
esac
for schema in "${schemas[@]}"; do
  agr schema "$schema" -o json >/dev/null || {
    echo "$scenario needs agr ${schema//./ }. $preview_hint" >&2; exit 1;
  }
done

if [[ "$scenario" == connect ]]; then
  command -v curl >/dev/null || { echo 'Required command is missing for connect: curl' >&2; exit 1; }
  if ! command -v node >/dev/null || ! command -v npx >/dev/null ||
     ! node -e 'process.exit(process.versions.node.split(".").map(Number).slice(0,2).reduce((v,n)=>v*100+n,0)>=2213 ? 0 : 1)'; then
    echo 'Warning: the optional acpx example needs npx and Node.js 22.13 or newer. Install them before running that example.' >&2
  fi
fi

agr status -o text
agr doctor --region "$AGR_REGION" -o text
python3 "$(dirname "$0")/check_prereqs.py" "$scenario"
echo "Preflight passed: $scenario ($AGR_REGION)."
