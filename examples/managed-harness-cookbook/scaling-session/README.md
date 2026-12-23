# Scaling, idle policy, and session persistence for a managed harness

This tutorial creates its own harness. At create time it sets the instance size, on-demand start, and idle pause through the initialization configuration; it then enables a session space and continues the same session on a new instance after the old one is deleted; finally it adjusts scaling directly with Deployment commands.

Complete the shared [prerequisites](../README.md#prerequisites) and [configuration](../README.md#configuration) before starting. Scaling and idle parameters mean exactly the same as for Deployments; see [Deployment scaling](../../deployment-cookbook/httpbin/scaling/README.md) and [Deployment lifecycle](../../deployment-cookbook/httpbin/lifecycle/README.md) for details.

## Who owns which settings

| Setting | Where to set it at `agr harness create` | How to change it after the first publish |
| --- | --- | --- |
| Engine, models, prompt, Skills, Plugins, MCP, session space | Harness draft | Run `agr harness update`, then create and publish a revision |
| Session affinity (`AffinityConfiguration`) | `Deployment` (`HarnessDeploymentConfiguration`) | Immutable after creation. Create a new Harness |
| Scaling (`ScalingConfiguration`) and idle policy (`LifecycleConfiguration`) | `Deployment` (`HarnessDeploymentConfiguration`) | `agr deployment update` |
| Deployment `Tags` | Unavailable in `HarnessDeploymentConfiguration` | Set or update directly with `agr deployment update` |
| Runtime role (`RoleArn`, supplied via `--role-arn`) and VPC network (`NetworkConfiguration` with `SubnetIds` and `SecurityGroupIds`) | `SandboxTool` (`HarnessSandboxToolConfiguration`) | Immutable after creation. Create a new Harness |
| `CustomConfiguration` with `Resources` (CPU, memory, storage) and `Env`, `StorageMounts`, and logging (`LogConfiguration`) | `SandboxTool` (`HarnessSandboxToolConfiguration`) | Use `agr tool update` to adjust resources, environment variables, logging, or existing image mounts |
| Tool `Description`, `Tags`, and `CustomConfiguration.SecurityContext` | Unavailable in `HarnessSandboxToolConfiguration` | Set or update directly with `agr tool update` |

The first publish uses the initialization configuration to create the Tool and Deployment. Subsequent publishes update the harness-managed image, startup arguments, and managed environment variables. They preserve changes made directly to the Tool or Deployment, including scaling, idle policy, and tags.

Defaults when the initialization configuration omits a value:

| Field | Default |
| --- | --- |
| `SandboxTool.CustomConfiguration.Resources` | `CPU: "2"`, `Memory: "2Gi"` |
| `Deployment.ScalingConfiguration` | `MinInstanceCount: 1`, `MaxInstanceCount: 1`, `MaxInstanceRequestConcurrency: 200` |
| `Deployment.LifecycleConfiguration` | `IdleTimeoutSeconds: 300`, `IdleAction: STOP` |
| `Deployment.AffinityConfiguration` | `Mode: BEST_EFFORT`, `HeaderName: X-Tencent-Agr-Affinity-Id` |

Sample output masks real values.

## 1. Set environment variables and create a session space

Run all commands below from the `scaling-session/` directory (if you are in `managed-harness-cookbook/`, run `cd scaling-session` first):

```bash
set -a
source ../.env
set +a
bash ../scripts/preflight.sh scaling-session &&

export MODEL_PROVIDER_NAME="harness-scaling-$HARNESS_NAME_SUFFIX" &&
export HARNESS_NAME="harness-scaling-$HARNESS_NAME_SUFFIX" &&
export SESSION_SPACE_NAME="harness-scaling-$HARNESS_NAME_SUFFIX"
```

A session space stores conversation history in the cloud. Instances access it using temporary credentials from the underlying Sandbox Tool's current `RoleArn`, so make sure this runtime role can read and write the chosen session space. Initially, this is the role supplied with `--role-arn`.

```bash
SESSION_SPACE_ID=$(python3 ../scripts/resources.py create scaling-session session-space \
  --name "$SESSION_SPACE_NAME") && export SESSION_SPACE_ID
```

The SpaceId is saved in `SESSION_SPACE_ID` and `.state/scaling-session.json`.

## 2. Register the model and create the harness

```bash
MODEL_PROVIDER_ID=$(python3 ../scripts/resources.py create scaling-session model-provider \
  --name "$MODEL_PROVIDER_NAME" \
  --tokenhub-api-key-id "$TOKENHUB_API_KEY_ID" \
  --model hy3) && export MODEL_PROVIDER_ID
```

Write the initialization configuration to a file. The role and VPC still come from `--role-arn`, `--subnet-id`, and `--security-group-id`; the CLI merges them into this object. The following sets instances to 1 CPU and 2Gi, allows scaling to zero with at most two instances, and pauses an instance after 60 idle seconds:

```bash
cat > init.json <<'EOF'
{
  "SandboxTool": {
    "CustomConfiguration": {
      "Resources": {"CPU": "1", "Memory": "2Gi"}
    }
  },
  "Deployment": {
    "ScalingConfiguration": {
      "MinInstanceCount": 0,
      "MaxInstanceCount": 2,
      "MaxInstanceRequestConcurrency": 50
    },
    "LifecycleConfiguration": {
      "IdleTimeoutSeconds": 60,
      "IdleAction": "PAUSE"
    }
  }
}
EOF
```

The omitted `AffinityConfiguration` uses the default. Create the harness with the session space enabled:

```bash
HARNESS_ID=$(python3 ../scripts/resources.py create scaling-session harness \
  --name "$HARNESS_NAME" \
  --engine pi \
  --engine-version 1.3.0 \
  --model "${MODEL_PROVIDER_ID}:hy3" \
  --session-space-id "$SESSION_SPACE_ID" \
  --role-arn "$AGR_ROLE_ARN" \
  --subnet-id "$HARNESS_SUBNET_ID" \
  --security-group-id "$HARNESS_SECURITY_GROUP_ID" \
  --initialize-configuration @init.json \
  --wait) && export HARNESS_ID
```

The helper saves the Harness, Tool and Deployment IDs. Inspect the underlying resources:

```bash
agr harness get "$HARNESS_ID" --region "$AGR_REGION" -o json \
  --jq '.Data.Harness.ResourceInfo'
```

```json
{"DeploymentId":"dpl-********","ToolId":"sdt-********"}
```

```bash
HARNESS_TOOL_ID=$(python3 ../scripts/resources.py get scaling-session ToolId) && export HARNESS_TOOL_ID
HARNESS_DEPLOYMENT_ID=$(python3 ../scripts/resources.py get scaling-session DeploymentId) && export HARNESS_DEPLOYMENT_ID
```

## 3. Confirm the initialization configuration

The underlying Deployment is an ordinary AGS Deployment and can be queried directly:

```bash
agr deployment get "$HARNESS_DEPLOYMENT_ID" --region "$AGR_REGION"
```

```text
Name:          hns-********-********
ID:            dpl-********
Tool:          sdt-********
Status:        ACTIVE
Tags:          <none>
Created:       <masked-time>
Updated:       <masked-time>
Scaling:
  Min Instances:                0
  Max Instances:                2
  Max Requests per Instance:    50
Lifecycle:
  Idle Action:                  PAUSE
  Idle Timeout:                 1m
Affinity:
  Mode:                         BEST_EFFORT
  Header:                       X-Tencent-Agr-Affinity-Id
```

`MinInstanceCount` is `0`, so there may be no instance yet:

```bash
agr instance list --tool-id "$HARNESS_TOOL_ID" --region "$AGR_REGION"
```

## 4. On-demand start and idle pause

The first request starts an instance and may be slower than later ones. Record the `SessionId` and `AffinityId` of this session for the next steps:

```bash
agr harness prompt "$HARNESS_ID" --region "$AGR_REGION" -o json \
  --jq '.Data | {AffinityId, Reply, SessionId}' \
  'Remember the code word "maple". Reply only with "OK".'
```

```json
{"AffinityId":"<masked-affinity-id>","Reply":"OK","SessionId":"<masked-session-id>"}
```

```bash
export HARNESS_SESSION_ID='replace-with-session-id'
export HARNESS_AFFINITY_ID='replace-with-affinity-id'
```

```bash
running_instance() {
  agr instance list --tool-id "$HARNESS_TOOL_ID" --region "$AGR_REGION" \
    --all -o json --jq '[.Data.Items[] | select(.Status == "RUNNING")] | if length == 1 then .[0].InstanceId else empty end'
}
HARNESS_INSTANCE_ID=$(running_instance) &&
test -n "$HARNESS_INSTANCE_ID" &&
printf 'Original instance %s\n' "$HARNESS_INSTANCE_ID"
```

The check saves the ID of the only `RUNNING` instance for this dedicated harness. Stop sending requests and wait at least 60 seconds, then query the Tool again with `agr instance list --tool-id "$HARNESS_TOOL_ID" --region "$AGR_REGION"` until that ID is `PAUSED`. Idle pause is asynchronous.

```text
ID                    TOOL                   STATUS  TIMEOUT  EXPIRES  MOUNTS  CREATED        KEEPALIVE MODE  KEEPALIVE TIMEOUT  AUTO PAUSE  AUTO RESUME
<masked-instance-id>  hns-********-********  PAUSED  0s       -        -       <masked-time>  -               -                  -           -
```

Check that the recorded instance is `PAUSED`, then continue with the same Session ID and Affinity ID. Verify that the reply contains `maple`, both IDs match, and the original instance is the only `RUNNING` instance. With `BEST_EFFORT`, a replacement instance could also remember the word after restoring the session from the session space.

```bash
test -n "${HARNESS_INSTANCE_ID:-}" && test -n "${HARNESS_SESSION_ID:-}" && test -n "${HARNESS_AFFINITY_ID:-}" &&
PAUSED_STATUS=$(agr instance get "$HARNESS_INSTANCE_ID" --region "$AGR_REGION" -o json --jq '.Data.Status') &&
test "$PAUSED_STATUS" = PAUSED &&
TURN_IDS=$(agr harness prompt "$HARNESS_ID" --region "$AGR_REGION" \
  --session-id "$HARNESS_SESSION_ID" \
  --affinity-id "$HARNESS_AFFINITY_ID" \
  -o json --jq '.Data | select(.StopReason == "end_turn" and (.Reply | test("\\bmaple\\b"; "i"))) | [.SessionId, .AffinityId] | @tsv' \
  'What was the code word?') &&
test "$TURN_IDS" = "$(printf '%s\t%s' "$HARNESS_SESSION_ID" "$HARNESS_AFFINITY_ID")" &&
RESUMED_INSTANCE_ID=$(running_instance) &&
test "$RESUMED_INSTANCE_ID" = "$HARNESS_INSTANCE_ID" &&
printf 'Verified original instance %s is RUNNING and remembered maple\n' "$RESUMED_INSTANCE_ID"
```

## 5. Continue the session on a new instance

Deleting an instance discards its local session files. With a session space, pi syncs session entries to the cloud, and a new instance restores them through `session/load`.

Before deleting, confirm that the conversation reached the cloud. A managed harness always uses its harness ID as the session UserId:

```bash
agr session list --region "$AGR_REGION" --space-id "$SESSION_SPACE_ID" --user-ids "$HARNESS_ID"
agr session event list --region "$AGR_REGION" --space-id "$SESSION_SPACE_ID" \
  --user-id "$HARNESS_ID" --session-id "$HARNESS_SESSION_ID"
```

Confirm that the events include the message containing `maple`. A successful prompt does not guarantee successful cloud synchronization. If the history is missing, wait and check the runtime role's session space permissions before deleting the instance.

Delete the original instance recorded above.

```bash
test -n "${HARNESS_INSTANCE_ID:-}" &&
agr instance delete "$HARNESS_INSTANCE_ID" --region "$AGR_REGION" --yes --wait
```

Check the endpoint again so the Deployment can start a replacement instance. If the check returns `ACP_UNAVAILABLE`, wait a moment and repeat it:

```bash
agr harness endpoint "$HARNESS_ID" --region "$AGR_REGION" --check
```

The old affinity value points at the deleted instance, so this time pass only `--session-id` and **not** `--affinity-id`. The replacement instance loads the same session from the session space:

```bash
test -n "${HARNESS_INSTANCE_ID:-}" && test -n "${HARNESS_SESSION_ID:-}" &&
RESTORED_SESSION_ID=$(agr harness prompt "$HARNESS_ID" --region "$AGR_REGION" \
  --session-id "$HARNESS_SESSION_ID" \
  -o json --jq '.Data | select(.StopReason == "end_turn" and (.Reply | test("\\bmaple\\b"; "i"))) | .SessionId' \
  'What was the code word?') &&
test "$RESTORED_SESSION_ID" = "$HARNESS_SESSION_ID" &&
REPLACEMENT_INSTANCE_ID=$(running_instance) &&
test -n "$REPLACEMENT_INSTANCE_ID" &&
test "$REPLACEMENT_INSTANCE_ID" != "$HARNESS_INSTANCE_ID" &&
printf 'Verified the session was restored on replacement instance %s\n' "$REPLACEMENT_INSTANCE_ID"
```

Immediately after deletion, restoration can briefly return `SESSION_RESTORE_FAILED` with HTTP `404` saying the sandbox instance was deleted. If the cloud history is present, wait a moment, repeat the endpoint check, and retry this restore command with the same SessionId and cwd, without the old affinity value.

Things to know about session spaces:

- All sessions of one harness share one UserId and are not separated by the chat users of your application. Track each SessionId's owner and authorize access in your application.
- Only one process should write a session at a time. Serialize requests per SessionId in your application; session persistence does not coordinate concurrent writers. Do not send turns to the same SessionId from two instances at once.
- Only the conversation history is restored; workspace files inside the instance are not migrated. Restore with the same `--cwd` used to create the session (default `/workspace`).
- Only the `pi` and `dsh` engines are supported. Remove the session space with `agr harness update <harness-id> --session-space-id ''`, then publish a new revision.

See the [Session Cookbook](../../session-cookbook/README.md) for implementation details.

## 6. Adjust the underlying Deployment directly

The initialization configuration cannot be changed through the harness, but you can adjust the underlying Deployment directly. The following sets the minimum instance count to 1 to keep one warm instance and remove cold-start latency. `--scaling-configuration` replaces the whole scaling object, so provide all three fields:

```bash
agr deployment update "$HARNESS_DEPLOYMENT_ID" \
  --region "$AGR_REGION" \
  --scaling-configuration '{
    "MinInstanceCount": 1,
    "MaxInstanceCount": 2,
    "MaxInstanceRequestConcurrency": 50
  }'

agr deployment get "$HARNESS_DEPLOYMENT_ID" --region "$AGR_REGION"
```

```text
Scaling:
  Min Instances:                1
  Max Instances:                2
  Max Requests per Instance:    50
```

Publishing a new harness revision later does not overwrite this change. Verify it yourself:

```bash
agr harness update "$HARNESS_ID" --region "$AGR_REGION" --system-prompt 'You are a helpful assistant.'
agr harness revision create "$HARNESS_ID" --region "$AGR_REGION" --publish --wait
agr deployment get "$HARNESS_DEPLOYMENT_ID" --region "$AGR_REGION"
```

`Min Instances` is still `1`.

Do not use `agr tool update` to change the harness-managed image, startup arguments, or platform-reserved environment variables; the next publish restores them from the revision. Environment variables you add yourself are kept.

## 7. Clean up

Delete the resources saved for this scenario. The helper reads the IDs, region and endpoint from `.state/`, waits for deletion, and verifies the result. You can run it again after an interrupted cleanup. It also deletes this harness's sessions and the session space created here.

```bash
python3 ../scripts/resources.py cleanup scaling-session --yes
rm -f init.json
```

## Common issues

| Symptom | Cause and fix |
| --- | --- |
| Create fails with `ROLE_ARN_CONFLICT` or `NETWORK_CONFLICT` | The role or network in `init.json` differs from the command-line flags. Set it in one place only |
| Create fails with `INVALID_NETWORK_MODE` | Managed harnesses support VPC only. Remove `NetworkMode` from `init.json` or set it to `VPC` |
| The first prompt is slow or returns `ACP_UNAVAILABLE` | `MinInstanceCount` is `0`, so an instance must start first. Retry shortly, or keep one warm instance as in step 6. If startup keeps failing, inspect Tool events as shown in [simple](../simple/README.md#common-issues) |
| A new instance forgets the conversation after the old one is deleted | Check the session space permissions of the underlying Tool's current `RoleArn`, use the same `--cwd` as when the session was created, and confirm the history with `agr session event list` before deleting an instance |
| Restore returns `SESSION_RESTORE_FAILED` with HTTP `404` immediately after deletion | Wait for requests to stop reaching the deleted instance, repeat `endpoint --check`, and retry with the same SessionId and cwd without the old affinity value |
| `session space delete` fails | The space still has sessions. Delete all sessions first |
