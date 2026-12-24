# AGS 预置沙箱镜像参考

这些目录提供腾讯云 AGS 预置沙箱工具的 Dockerfile 参考，可用于了解镜像结构、查看运行时服务，或选择最接近需求的预置镜像作为自定义 Tool 镜像起点。

| 目录 | 对应预置沙箱工具 | 说明 |
| --- | --- | --- |
| [`sandbox-code`](./sandbox-code/) | 代码解释器 | 代码执行、文件与进程 API、Jupyter、code service |
| [`sandbox-browser`](./sandbox-browser/) | 浏览器沙箱 | Chromium、CDP、noVNC、nginx browser gateway、AGS 运行时访问 |
| [`sandbox-aio`](./sandbox-aio/) | All-in-one 沙箱 | 代码解释器、浏览器、VS Code、WebShell、gateway 健康检查 |

每个 `sandbox-*` 目录都使用当前目录下的 `Dockerfile` 构建镜像，并提供本地 `Makefile`。

默认镜像仓库 `ccr.ccs.tencentyun.com/ags-image` 是 AGS 官方镜像仓库。拉取或本地打 tag 可以直接使用该仓库；推送到该仓库需要维护者权限。普通用户发布自己的镜像时应覆盖 `DOCKER_REGISTRY`。

当前镜像仅支持 `linux/amd64`，因为 Dockerfile 使用了 amd64 专用的上游二进制。

第三方来源说明见 [`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md)。
