# 磁盘 cookbook

与沙箱存储相关的示例。每个子目录都是一个独立示例，各自带有 `README`、`Makefile` 和依赖文件，进入目录后按其说明执行即可。

| 示例 | 演示内容 | 适用场景 |
|---|---|---|
| [`system-disk`](./system-disk/README_zh.md) | 声明系统盘（挂载在 `/` 的根文件系统）大小：创建工具时声明、启动沙箱时按实例覆盖 | 镜像或业务需要比默认更大的根分区 |
| [`agentcbs-volume`](./agentcbs-volume/README_zh.md) | 通过 VolumeTemplate 挂载 AgentCBS 持久化数据盘，数据在沙箱之外保留 | 数据需要跨沙箱保留，或某个路径需要独立块设备 |

## 系统盘与 AgentCBS 数据盘的区别

- **系统盘**是可写的根文件系统。大小在沙箱启动时确定，随沙箱一起回收，不在沙箱之间共享。
- **AgentCBS 数据盘**是单独挂载到指定路径的块设备。沙箱销毁后数据仍在，同一个 `VolumeTemplate` 加上相同的 `reuse_key` 会再次挂载同一块盘。

两者可以同时使用：较大的系统盘放镜像与依赖，AgentCBS 数据盘放需要长期保留的数据。

## 快速开始

两个示例都需要腾讯云 API 密钥，以及 AGS 拉取镜像时扮演的角色 `ROLE_ARN`；`agentcbs-volume` 还需要数据面的 AGS API Key。

每个示例用 `make setup` 安装各自依赖，`make run` 首次运行也会自动安装。在本目录执行 `make setup`、`make run` 只会打印两个示例的命令与 README 位置。

```bash
cd system-disk
cp .env.example .env    # 填写凭证与 ROLE_ARN
make run
make cleanup
```

```bash
cd agentcbs-volume
cp .env.example .env    # 另需填写 E2B_API_KEY
make run
make cleanup
```

两个示例都可以通过环境变量调整容量（系统盘用 `TOOL_DISK` / `INSTANCE_DISK`，数据盘用 `VOLUME_CAPACITY`）；可选规格与账号配额见各自的 README。新账号每块盘上限为 20Gi，两个示例的默认容量都在该上限之内，因此可以直接运行。
