# 将 QCOW2 虚拟机镜像转换为容器镜像

> [!IMPORTANT]
> **如需自定义 OSWorld，优先基于官方提供的 OSWorld 基础镜像构建。** 若只需安装软件、修改配置或放入任务数据，请采用[基础镜像使用指南](image-guide.zh-CN.md)中的 Dockerfile 方式——该路径保留了已验证的桌面、启动链路与存储适配，也更容易定位改动引入的问题。

本文介绍将 Linux QCOW2 虚拟磁盘提取 rootfs、完成容器化适配并打包为 OCI 镜像的通用流程（不要求源镜像包含 OSWorld 或桌面），并在文末给出官方 OSWorld QCOW2 的完整适配脚本与实测记录。

**请先明确边界**：导出文件系统和生成容器镜像成功，**不代表**镜像能在 AGS 的 Cube 环境中正常启动，也不代表原有业务完全兼容。原 VM 中的自定义启动脚本、硬件/设备等待、磁盘挂载、网络管理或第三方安全软件，都可能导致启动失败、就绪超时或桌面黑屏。这是一套**需要人工审查的迁移流程**，而非适用于任意 QCOW2 的一键转换器。

**本文目录**：[选择迁移方式](#先选择迁移方式) · [1. 准备工具与空间](#1-准备工具和磁盘空间) · [2. 校验与识别根分区](#2-校验磁盘并识别根文件系统) · [3. 审查与适配](#3-审查并适配运行环境) · [4. 导出并打包 OCI](#4-导出-rootfs生成容器镜像) · [5. 推送与 AGS 验证](#5-推送到自己的仓库在-ags-验证) · [官方 OSWorld QCOW2 实操示例](#示例osworld-官方-qcow2-的迁移实例) · [故障排查](#启动失败时先查什么)

## 先选择迁移方式

| 需求 | 推荐方式 |
| --- | --- |
| 安装工具、依赖或添加业务数据 | 基于合适的容器基础镜像编写 Dockerfile；OSWorld 场景优先使用官方 base OCI |
| 只需要旧 VM 中的部分文件 | 从旧镜像提取所需文件，再 `COPY` 到合适的容器基础镜像 |
| 必须完整保留旧 VM 的系统与应用环境 | 按本文流程提取 rootfs、逐项适配并在目标地域实测 |
| 依赖原内核、特定 GPU/虚拟设备或主机级服务 | 先确认这些依赖能否移除或替换，不可直接承诺迁移成功 |

QCOW2 是虚拟磁盘格式，而 OCI 镜像包含的是容器文件系统与启动配置。迁移后由 Cube 提供运行内核和设备环境，不会执行原 QCOW2 中的 GRUB、EFI 引导或内核；仅执行 `qemu-img convert` 只能转换磁盘格式，无法完成容器化适配。

## 1. 准备工具和磁盘空间

以下示例面向 **Linux/amd64、Ubuntu/Debian、systemd、单 ext4 根文件系统**。Windows、其他架构、加密分区、多系统或独立 `/usr`、`/var`、`/home` 分区不能直接照抄。

所有转换命令需在 Linux 宿主机执行，依赖 Docker、`qemu-img` 和 `libguestfs`。确认已安装 Docker 后，在 Ubuntu/Debian 上安装其余工具并自检：

```bash
sudo apt-get update
sudo apt-get install -y qemu-utils libguestfs-tools
docker version
libguestfs-test-tool
```

执行前请注意：

- **磁盘空间**：需同时容纳源镜像、写时复制工作副本、导出的 `rootfs.tar` 以及 Docker 本地镜像层，不能只按 QCOW2 压缩包大小估算。以文末 12.3 GB 的官方 OSWorld 压缩包为例，建议至少预留 **60–80 GB** 可用空间。
- **源镜像准备**：先正常关机（避免脏文件系统），再获取完整 QCOW2 及来源方提供的 SHA256 校验和。
- **libguestfs 环境**：本流程通过 `libguestfs` 离线读写镜像，无需手动挂载源盘或启动原 VM。`libguestfs` 会启动辅助 QEMU 环境，有无 KVM 加速会显著影响大镜像的导出耗时；在部分 Ubuntu 宿主机上，若 `libguestfs-test-tool` 报错无法读取 `/boot/vmlinuz-*`，需确认当前用户具备相应读权限。

## 2. 校验磁盘并识别根文件系统

以下第 2–4 步命令请在**同一个 Bash 会话**中执行，先替换源文件路径和预期 SHA256：

```bash
set -euo pipefail
SOURCE="$(realpath /path/to/source.qcow2)"
WORK="$(mktemp -d "$HOME/qcow2-migrate.XXXXXX")"
EXPECTED_SHA256='替换为来源方提供的64位SHA256'

printf '%s  %s\n' "$EXPECTED_SHA256" "$SOURCE" | sha256sum -c -
qemu-img info -f qcow2 --output=json "$SOURCE"
```

查看输出中的格式、虚拟磁盘容量、`backing-filename` 及外部数据文件字段。如存在外部依赖，请先向来源方获取校验完整的独立镜像，不要跟随不明路径继续操作。

确认无外部依赖后，检查 QCOW2 元数据并创建只写入变更的工作副本（原文件保持只读，导出完成前不要删除或移动原文件，也不要对原文件运行自动修复）：

```bash
qemu-img check -f qcow2 "$SOURCE"
qemu-img create -f qcow2 -F qcow2 -b "$SOURCE" "$WORK/working.qcow2"
virt-filesystems --format=qcow2 -a "$WORK/working.qcow2" --all --long -h
virt-inspector --format=qcow2 -a "$WORK/working.qcow2" > "$WORK/inspection.xml"
```

> [!NOTE]
> `qemu-img check` 仅校验 QCOW2 容器元数据，不检查内部的 ext4 文件系统。发现文件系统异常时应在工作副本上诊断修复，切勿忽略错误直接导入。

查看 `$WORK/inspection.xml` 中的 `<root>` 节点（以及操作系统、架构和挂载点信息）或对照 `virt-filesystems` 输出，确定根文件系统设备。下面的 `/dev/sda3` **仅为示例**，请替换为实测根设备（也可能是 LVM 逻辑卷），切勿误选 EFI 或 `/boot` 分区：

```bash
ROOT_DEVICE=/dev/sda3
guestfish --ro --format=qcow2 -a "$WORK/working.qcow2" \
  -m "$ROOT_DEVICE":/ cat /etc/os-release
guestfish --ro --format=qcow2 -a "$WORK/working.qcow2" \
  -m "$ROOT_DEVICE":/ cat /etc/fstab
```

如果关键目录位于独立分区，需先规划合并策略，仅导出根分区会漏掉这些文件；本文后续命令默认针对已确认的单根文件系统。

对于 ext4，在**未挂载**状态下执行一次只读一致性检查：

```bash
guestfish --ro --format=qcow2 -a "$WORK/working.qcow2" <<EOF
run
debug sh "e2fsck -fn $ROOT_DEVICE"
EOF
```

请人工检查完整输出，不要仅凭退出码判断。若发现 inode、目录或校验和错误，先留存诊断记录，再另建副本修复并复查；关键业务文件仍需对照来源校验和或软件包清单核对，避免将“文件系统修复成功”等同于“文件内容完好”。

## 3. 审查并适配运行环境

修改工作副本前，先全面审查镜像内的 systemd unit、启动脚本和软件依赖。建议将所有改动沉淀为版本可控的 `adapt.sh`，便于重复构建与回退：

| 检查项 | 需处理的内容 |
| --- | --- |
| 挂载配置 | 移除对原磁盘 UUID、EFI、swap 及数据盘的启动依赖，不原样保留 VM 的 `/etc/fstab` |
| VM 集成服务 | 排查 cloud-init、guest agent、ACPI、内核模块加载等服务，仅禁用确认不再需要的项目 |
| 自定义服务 | 排查 `Requires=`/`After=`、无限重试脚本、设备等待与第三方守护进程，避免阻塞启动或陷入重启循环 |
| 网络配置 | 去除对原网卡名、固定 IP 和失效 DNS 的假设，避免自定义脚本覆盖容器运行时网络 |
| 业务服务 | 核对服务依赖、运行用户、工作目录、监听地址和端口，保留业务必需接口 |
| 设备与 systemd | 验证 `/dev/null` 等设备权限、cgroup 可见性与 PID 1，不依赖 VM 静态保存的 `/dev` |
| 共享内存（按需） | 按业务需要配置 `/dev/shm` 并在真实沙箱中核对；构建期的临时挂载不会保留到运行时 |
| DinD（按需） | 需要运行嵌套 Docker 时，核对 Docker/containerd 数据目录、cgroup 与存储驱动 |
| 身份与缓存 | 清理 machine-id、旧 SSH 主机密钥、浏览器锁文件、socket、历史日志及可重建缓存；检查各用户目录下的残留凭证 |

**仅当镜像包含桌面或 OSWorld 时**，再补充检查图形环境：无物理显卡时配置 dummy Xorg，核对桌面自动登录、Xauthority 和会话 D-Bus；如需远程桌面，配置 x11vnc/noVNC 等服务。OSWorld 场景建议 `/dev/shm` 至少 4 GiB 并核对 OSWorld server；无桌面业务无需安装或验证这些组件。

不要按固定黑名单粗暴删除用户服务，也不要无差别清空系统目录；建议先验证核心功能，再按需裁剪无用的 boot 文件、内核模块、固件和缓存，避免破坏安装脚本或特定任务。同时不要把单一环境变量或驱动替换当作通用修复方案。

将审查完成的脚本在工作副本内执行（使用 `--no-logfile` 避免在镜像内留下日志）：

```bash
# adapt.sh 由你根据审查结果编写；在镜像内执行，切勿直接在宿主机运行。
ADAPT_SCRIPT="$(realpath /path/to/adapt.sh)"
virt-customize --format qcow2 -a "$WORK/working.qcow2" --no-logfile --run "$ADAPT_SCRIPT"
```

下面仅给出清理挂载配置的最小片段示例（**不是完整的桌面或 systemd 适配脚本**），适用于已确认单根文件系统、无需保留原 fstab 的场景：

```sh
#!/bin/sh
set -eu
cp -a /etc/fstab /etc/fstab.vm-backup
printf '# Mounts are supplied by the container runtime.\n' > /etc/fstab
rm -f /swapfile
```

## 4. 导出 rootfs，生成容器镜像

适配完成后离线导出文件树。导出时务必保留数字 UID/GID、扩展属性和 ACL，**切勿**先以普通用户解包到宿主机目录再重新打包，以免丢失文件权限与属主。选项详见 [guestfish tar-out 文档](https://libguestfs.org/guestfish.1.html#tar-out)。

```bash
guestfish --ro --format=qcow2 -a "$WORK/working.qcow2" -m "$ROOT_DEVICE":/ \
  tar-out / "$WORK/rootfs.tar" numericowner:true xattrs:true acls:true selinux:true

CUSTOM_IMAGE='ccr.ccs.tencentyun.com/YOUR_NAMESPACE/qcow2-migrated:YOUR_NEW_VERSION'
docker import --platform=linux/amd64 \
  --change 'USER root' \
  --change 'ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin' \
  --change 'CMD ["/sbin/init"]' \
  --change 'STOPSIGNAL SIGRTMIN+3' \
  "$WORK/rootfs.tar" "$CUSTOM_IMAGE"
docker image inspect "$CUSTOM_IMAGE"
```

导入注意点：

- 本步生成的是容器文件系统镜像，不是运行中 VM 的内存快照；切勿将 QCOW2 或含分区表的 raw 磁盘直接传给 `docker import`。
- `docker import` 不会自动补齐应用所需的环境变量、工作目录、端口或健康检查，请按服务需要通过 `--change` 补充，并核对文件 capability 等特殊权限（参见 [Docker import 文档](https://docs.docker.com/reference/cli/docker/image/import/)）。
- 上述示例以 systemd 的 `/sbin/init` 作为 PID 1；若只运行单个业务进程，请按实际应用调整 `CMD`、`USER` 和 `STOPSIGNAL`。桌面应用可按显示编号补充 `DISPLAY`（例如 `--change 'ENV DISPLAY=:0'`）。
- `EXPOSE` 不会自动启动服务，也不能代替 AGS Tool 的端口配置。本流程直接输出标准 OCI 镜像，客户无需自行制作 2 MiB 对齐的 Cube ext4；自动快照由平台完成，但不会替你修复镜像内部的依赖问题。

确认 `docker image inspect` 正常且后续推送完成后，可清理 `$WORK` 目录释放磁盘空间（`rm -rf "$WORK"`）。

## 5. 推送到自己的仓库，在 AGS 验证

```bash
docker login ccr.ccs.tencentyun.com
docker push "$CUSTOM_IMAGE"
```

也可推送到自己的企业版 TCR（若目标 CCR 或 TCR 仓库为私有，在 AGS 侧需配置 `ROLE_ARN`）。请固定版本 tag 并记录推送后的 digest，不要覆盖已使用的 tag；使用个人版 CCR 且希望按 digest 引用时，请采用 `<仓库>:<tag>@sha256:<digest>` 格式。镜像推送前请再次确认不包含云密钥、模型 API Key、浏览器登录态或敏感数据。

### 通用验证流程

1. 创建自定义 Tool，指向刚推送的镜像版本，并按业务配置启动命令、资源、环境变量、端口和就绪探针（探针应检查自身业务接口，无需提供 OSWorld 的 `/platform` 或 `/screenshot`）。
2. 启动实例，核对主进程、启动日志、文件权限、必要挂载与网络连通性；使用 systemd 时执行 `systemctl --failed` 排查失败单元与重启循环。
3. 验证核心业务接口与代表性操作；涉及持久化、共享内存或嵌套 Docker 时逐项实测。无桌面镜像无需验证 noVNC、Chrome 或截图。
4. 如需使用自动快照，在 Tool 名称中包含 `auto-snapshot`。等快照变为 `READY` 后，停止旧实例并重新创建新实例，再跑一遍同样的业务检查——快照尚未就绪时的常规启动不能代替恢复验证。
5. 务必在实际使用的目标地域完成验收，结束后清理测试实例和 Tool。

### OSWorld 镜像的验证示例

> [!WARNING]
> **以下命令仅适用于提供 OSWorld server 和桌面的镜像。** 本 cookbook 的 `demo.py`、`make quickstart` 和 `make smoke` 均调用 OSWorld 专用接口，不是通用容器镜像验证工具。

回到 `examples/osworld-custom-image` 目录，按 [README](../README_zh.md) 执行 `make setup`，在 `.env` 中填好云凭证、地域并将 `CUSTOM_IMAGE` 设为刚推送的镜像地址。若此前跑过旧测试，先执行 `make clean`。**不要执行 `make copy` 或 `make build`**：前者会复制官方 base，后者会构建 Claude Code 示例，都不是验证刚迁移的镜像。

示例默认约定 `/sbin/init`、OSWorld API（5000）和 noVNC（5910）等配置；若镜像约定不同，请先适配镜像或调整运行配置再执行：

```bash
# 1. 先冷启动自检（该临时 Tool 不触发自动快照），完成后清理：
uv run python scripts/demo.py smoke --cold --state-dir .state/qcow2-check
uv run python scripts/demo.py clean --state-dir .state/qcow2-check

# 2. 创建带自动快照的 Tool 并打开桌面：
make quickstart
make snapshot
```

OSWorld 场景重点核对项：

- `/platform` 返回成功不代表桌面已就绪，截图须呈现真实桌面画面而非黑屏或占位图。
- noVNC 可正常交互，键鼠、剪贴板以及文件上传/下载、命令执行接口均可用。
- PID 1 为 systemd，检查 `systemctl --failed` 及相关日志，确认无重启循环。
- `df -h /dev/shm` 至少为 4 GiB，实测打开 Chrome 及目标任务软件。
- 运行代表性 OSWorld 任务；需要 DinD 时另行验证 Docker pull/run/build、网络与卷。
- 在目标地域分别验证常规启动与快照恢复，不能仅以构建机上的本地 Docker 测试代替。

> [!NOTE]
> `--cold` 仅关闭该测试 Tool 的自动制快照触发；若账号内已存在相同镜像与配置的快照，仍需核对实际启动记录，不能仅凭 Tool 名称或耗时断定未复用快照。

等 `make snapshot` 显示 `READY` 后，停止当前实例但保留 Tool，再启动新实例复测桌面与任务，完成真正的快照恢复验证：

```bash
make stop
make quickstart
```

验收结束后运行 `make clean` 清理本示例的实例和 Tool。仅转换格式或通过一次健康检查都不等同于任务兼容；每次更新镜像或配置后均应重新验证。

## 示例：OSWorld 官方 QCOW2 的迁移实例

我们按上述流程实测了 [OSWorld 官方 Ubuntu 镜像](https://huggingface.co/datasets/xlangai/ubuntu_osworld/tree/a5d9c3eaae98eebf6e3a0beb84e7e47cf72ae133)，固定输入信息如下：

| 项目 | 本次实测内容 |
| --- | --- |
| 数据集 revision | `a5d9c3eaae98eebf6e3a0beb84e7e47cf72ae133` |
| 下载文件 | `Ubuntu.qcow2.zip`（12,273,896,463 字节） |
| ZIP SHA256（与来源 LFS 元数据一致） | `b795b6cd4c69b252c1b4f10150a347795555032501b60fd031751ed09b896712` |
| 解压后 QCOW2 SHA256（本次实测） | `6bf667a852b3c307f61d9f09c42559351f45e0607e428b4997becf534cf4d313` |
| 原系统 | Ubuntu 22.04.3 LTS，x86_64 |
| 根文件系统 | `/dev/sda3`（ext4），不导出 EFI 分区 |

该镜像无法只靠导出文件运行：原镜像自带 GDM 自动登录和 OSWorld server，但缺少 dummy Xorg 驱动、x11vnc、noVNC 和 websockify。我们通过以下两个仓库内置脚本补装组件、配置 1920×1080 显示与远程桌面、清理原 fstab 与无用 VM 服务、修正 `/dev/null` 权限并确保 `/dev/shm` 至少 4 GiB（保持原 OSWorld server 代码不变，仅补充访问桌面所需的 `XAUTHORITY`）：

- [adapt.sh](../scripts/qcow2/osworld-official/adapt.sh)：安装显示与远程桌面组件，配置 fstab、systemd 服务、设备权限及共享内存。
- [finalize.sh](../scripts/qcow2/osworld-official/finalize.sh)：检查常见凭证残留，清理旧 SSH 密钥和 machine-id，配置开机生成 SSH 主机密钥，并记录包版本与 OSWorld server 校验和。

> [!CAUTION]
> 上述两个脚本**专用于上表中的官方 OSWorld 镜像**，强依赖 Ubuntu 22.04、UID 1000 的 `user` 用户、GDM 自动登录和 `/home/user/server/main.py`，且会修改服务配置、删除 swap 文件并清理 SSH 密钥与日志。其他镜像请自行编写适配脚本。**切勿在宿主机上直接执行这两个脚本**，只能通过 `virt-customize --run` 在镜像内执行。

完成第 2 步校验并创建 `$WORK/working.qcow2` 后，在 `examples/osworld-custom-image` 目录下执行以下命令替代第 3 步的自定义 `adapt.sh`（沿用前文的 `$WORK`；第一条命令安装包时需要 `virt-customize` 能访问 Ubuntu 软件源）：

```bash
SCRIPT_DIR="$(realpath scripts/qcow2/osworld-official)"
virt-customize --format qcow2 -a "$WORK/working.qcow2" --no-logfile \
  --run "$SCRIPT_DIR/adapt.sh"
virt-customize --format qcow2 -a "$WORK/working.qcow2" --no-logfile \
  --run "$SCRIPT_DIR/finalize.sh"
```

随后按第 4、5 步导出、推送并执行 OSWorld 验证。脚本不包含 DinD 适配、不替换原 OSWorld server，也不执行文件系统自动修复。

### 实测结果

- **镜像体积**：导出的 `rootfs.tar` 约 15.96 GB，推送后的压缩层约 8.60 GB（为保留完整桌面环境未批量删除应用，未额外适配 DinD）。
- **常规启动（广州地域）**：通过——1920×1080 截图正常、noVNC RFB 握手正常、PID 1 为 systemd、`/dev/shm` 为 4 GiB，命令执行、Python 执行、文件上传/下载往返、键盘呼出终端写入文件及打开 Chrome 渲染测试页均通过。
- **自动快照制作与恢复**：通过——等待快照 `READY` 后执行停机重开，上述全部桌面、接口与交互检查均再次通过。
- **已知注意事项**：原镜像内置的 Chrome 130 会弹出版本更新提示，可能遮挡任务界面。本次未自动升级浏览器；正式用于评测前请按任务要求固定浏览器版本并检查弹窗及首次启动行为。

以上实测仅证明该固定版本经适配后可正常运行，不代表任意 QCOW2 或全部 Benchmark 任务均已验证。常规 OSWorld 定制仍强烈推荐基于官方 base OCI 构建。

## 启动失败时先查什么

| 现象 | 优先排查项 |
| --- | --- |
| systemd 长时间等待、就绪超时 | `/etc/fstab`、挂载 unit、原磁盘/设备依赖、自定义服务的 `After=`/`Requires=` |
| 业务接口无法访问 | 服务进程状态、监听地址（是否仅监听 `127.0.0.1`）、AGS 端口配置与业务日志 |
| 桌面场景：截图黑屏或 noVNC 不可用 | Xorg / dummy 驱动、显示配置、桌面会话、Xauthority、服务运行用户 |
| 桌面场景：桌面反复退出、Chrome 崩溃 | `/dev/shm` 容量、`/dev/null` 等设备权限、浏览器锁文件、应用日志 |
| Docker 无法启动或 build 失败 | 数据目录文件系统、cgroup、存储驱动（base OCI 的 DinD 适配不会自动继承） |
| 镜像制作成功但 Cube 启动失败 | 原内核/驱动依赖、权限与设备假设、缺失文件、第三方启动或安全服务 |

排查或提单时请保留失败时间、地域、Tool ID、Instance ID、镜像 digest 及相关服务日志。若问题源于原 VM 的深度定制，建议将所需软件与数据迁回标准容器基础镜像。
