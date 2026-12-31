# Set kernel limits for a non-root sandbox

[中文](README_zh.md)

Applications that map many regions of memory or watch large file trees can reach Linux kernel limits. Pass the settings below when creating an AGS custom sandbox. The application starts with the new limits and can keep its non-root user without running `sudo` or writing to `/proc/sys`.

## Use in an existing application

Add this argument to the Python E2B SDK call to `Sandbox.create(...)`. Merge the keys with any existing metadata. Supply either or both values as positive decimal integer strings.

```python
metadata={
    "x-ags-vm-max-map-count": "1048576",
    "x-ags-fs-inotify-max-user-watches": "1048577",
}
```

| Kernel setting | Scope | Shanghai baseline | Configured |
| --- | --- | ---: | ---: |
| `vm.max_map_count` | Memory map areas per process | 65530 | 1048576 |
| `fs.inotify.max_user_watches` | inotify watches per real user ID | 14148 | 1048577 |

Baseline values vary. The example uses distinct values to make verification easy. Choose limits for your workload. Read the live values inside the new sandbox with these commands.

```sh
cat /proc/sys/vm/max_map_count
cat /proc/sys/fs/inotify/max_user_watches
```

## Reproduce the comparison

This optional test requires Docker, uv, Python 3.10+, an AGS API key and permission to create custom tools. Registry storage and sandbox usage may incur charges.

1. Build and push the [test image](Dockerfile) from this directory. Replace `IMAGE` with an image reference accessible to AGS.

   ```sh
   export IMAGE=registry.example.com/team/sysctl-probe:v1
   docker buildx build --platform linux/amd64 -t "$IMAGE" --push .
   ```

2. Create a custom tool in Shanghai with that image. Keep its user and entrypoint, expose TCP port 8080 and configure an HTTP health check on `/`. Alternatively, use an existing non-root Node.js image with command `node` and two arguments, `-e` and the full contents of [probe.cjs](probe.cjs). The Shanghai test used this approach. The probe serves only the process privileges and kernel values captured at startup.
3. Inject your original AGS key as `E2B_API_KEY` through your secret manager. Run the following commands. uv installs the pinned SDK automatically.

   ```sh
   export E2B_DOMAIN=ap-shanghai.tencentags.com
   export AGS_TEMPLATE='replace-with-test-tool-id'
   uv run verify.py
   ```

The [script](verify.py) creates a baseline sandbox and a configured sandbox in sequence. It checks that PID 1 has nonzero real and effective UIDs, empty permitted and effective capability sets, and the requested limits in the configured sandbox. Expect `baseline`, `configured` and `PASS`. The script calls `kill()` after each check and sets a 90-second sandbox timeout. Remove the dedicated tool and unused test image afterwards.

## Troubleshooting

- **400 UnsupportedOperation** — These keys require a Custom or SWEbench instance. The standard `code-interpreter-v1` template rejected them in Shanghai.
- **401 or key format error** — Check the region and keep the original key prefix. The script disables the SDK's local hexadecimal format check. AGS still authenticates requests.
- **PID or privilege check fails** — Set a non-root `USER` and start Node.js directly so a shell or supervisor does not take PID 1.
