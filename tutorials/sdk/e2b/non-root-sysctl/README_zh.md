# 在非 root 沙箱中设置内核参数

[English](README.md)

应用创建大量内存映射或监听大量文件时，可能触及 Linux 内核限制。在创建 AGS 自定义沙箱时传入以下 `metadata`，应用启动时就能使用新值。镜像可以保留原来的非 root 用户，无需执行 `sudo` 或写入 `/proc/sys`。

## 在现有应用中使用

将下面的参数加入 Python E2B SDK 的 `Sandbox.create(...)` 调用。若已有 metadata，请合并字典。可以只设置需要的一项，值为十进制正整数字符串。

```python
metadata={
    "x-ags-vm-max-map-count": "1048576",
    "x-ags-fs-inotify-max-user-watches": "1048577",
}
```

| 内核参数 | 限制范围 | 上海实测对照组 | 配置后 |
| --- | --- | ---: | ---: |
| `vm.max_map_count` | 单个进程的内存映射区域数 | 65530 | 1048576 |
| `fs.inotify.max_user_watches` | 每个真实用户 ID 的 inotify 监听数 | 14148 | 1048577 |

对照值会随环境变化。示例用两个不同的值方便核对，请按负载选择限额。可在新沙箱内直接读取实际值。

```sh
cat /proc/sys/vm/max_map_count
cat /proc/sys/fs/inotify/max_user_watches
```

## 复现实验

以下步骤仅用于独立验证。需要 Docker、uv、Python 3.10+、AGS API Key 和创建自定义工具的权限。镜像仓库及沙箱可能产生费用。

1. 在本目录构建并推送[测试镜像](Dockerfile)，将 `IMAGE` 改成 AGS 可以拉取的镜像地址。

   ```sh
   export IMAGE=registry.example.com/team/sysctl-probe:v1
   docker buildx build --platform linux/amd64 -t "$IMAGE" --push .
   ```

2. 在 AGS 上海地域创建自定义工具，选择该镜像，保留默认用户和入口，配置 TCP 端口 8080 和 HTTP 健康检查路径 `/`。也可以使用已有的非 root Node.js 镜像，启动命令填 `node`，两个参数分别填 `-e` 和 [probe.cjs](probe.cjs) 的完整内容。上海实测采用了这一方式。探针只返回启动时的进程权限和两个内核值。
3. 通过密钥管理工具将原始 AGS API Key 注入环境变量 `E2B_API_KEY`，再运行下列命令。uv 会自动安装固定版本的 SDK。

   ```sh
   export E2B_DOMAIN=ap-shanghai.tencentags.com
   export AGS_TEMPLATE='替换为测试工具 ID'
   uv run verify.py
   ```

[验证脚本](verify.py) 依次创建对照组和配置组，检查 PID 1 的实际及有效 UID 均非零、许可和有效能力集均为空，并核对配置组的两个值。成功时输出 `baseline`、`configured` 和 `PASS`。脚本在每次检查后调用 `kill()`，实例超时为 90 秒。实验结束后请删除专用工具和不再使用的镜像。

## 排查问题

- **400 UnsupportedOperation**：这两个键仅适用于 Custom 或 SWEbench 实例。上海实测普通 `code-interpreter-v1` 模板拒绝了请求。
- **401 或密钥格式错误**：确认地域及原始密钥，保留密钥前缀。脚本关闭了 SDK 本地的十六进制格式检查，AGS 仍会执行鉴权。
- **PID 或权限检查失败**：确保镜像设置了非 root 的 `USER`，直接启动 Node.js，避免让 shell 或其他进程占据 PID 1。
