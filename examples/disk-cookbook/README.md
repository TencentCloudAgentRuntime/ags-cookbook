# Disk cookbook

Examples about sandbox storage. Each subdirectory is a self-contained example
with its own `README.md`, `Makefile` and dependency file — `cd` into it and
follow its instructions.

| Example | What it demonstrates | When you need it |
|---|---|---|
| [`system-disk`](./system-disk/README.md) | Declare the size of the system disk (the root filesystem at `/`), on the SandboxTool and per sandbox start | Your image or workload needs more root space than the default |
| [`agentcbs-volume`](./agentcbs-volume/README.md) | Attach a persistent AgentCBS volume through a VolumeTemplate and keep its data across sandboxes | Data must survive the sandbox, or a path needs a dedicated block device |

## System disk vs. AgentCBS volume

- The **system disk** is the writable root filesystem. Its size is fixed when
  the sandbox starts, it is recycled with the sandbox, and it is not shared
  between sandboxes.
- An **AgentCBS volume** is a separate block device mounted at a path you
  choose. It is retained after the sandbox is gone, and the same
  `VolumeTemplate` plus `reuse_key` mounts the same volume again next time.

A sandbox can use both: a larger system disk for the image and dependencies, and
an AgentCBS volume for data that has to outlive it.

## Quick start

Both examples need Tencent Cloud API credentials and a CAM role that AGS
assumes to pull the sandbox image (`ROLE_ARN`). `agentcbs-volume` additionally
needs an AGS API key for the data plane.

Each example installs its own dependencies with `make setup`; `make run` also
does it on the first run. In this directory, `make setup` and `make run` only
print the commands and READMEs of the two examples.

```bash
cd system-disk
cp .env.example .env    # fill in the credentials and ROLE_ARN
make run
make cleanup
```

```bash
cd agentcbs-volume
cp .env.example .env    # also set E2B_API_KEY
make run
make cleanup
```

Both examples accept larger or smaller disks through environment variables
(`TOOL_DISK` / `INSTANCE_DISK` for the system disk, `VOLUME_CAPACITY` for the
volume); see each README for the supported sizes and the account quota. A new
account allows 20Gi per disk, and both examples default to sizes within that
limit, so they run as is.
