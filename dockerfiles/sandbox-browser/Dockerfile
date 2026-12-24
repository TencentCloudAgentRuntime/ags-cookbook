FROM debian:trixie

ARG DEBIAN_FRONTEND=noninteractive

# Use Tencent Debian mirror. / 使用腾讯 Debian 镜像源。
RUN sed -i "s@http://deb.debian.org/debian@http://mirrors.tencent.com/debian@g" /etc/apt/sources.list.d/debian.sources

ENV LANG=C.UTF-8
ENV LC_ALL=C.UTF-8

### Install X11 environment and tools. / 安装 X11 环境和必要工具。
RUN apt-get update &&\
    apt-get -y install xvfb x11vnc novnc &&\
    apt-get -y install chromium &&\
    apt-get -y install sudo procps xz-utils fonts-noto-cjk &&\
    apt-get -y install nginx &&\
    apt-get clean && rm -rf /var/lib/apt/lists/*

# Install s6-overlay. / 安装 s6-overlay。
ADD https://github.com/just-containers/s6-overlay/releases/download/v3.1.6.2/s6-overlay-noarch.tar.xz /tmp
ADD https://github.com/just-containers/s6-overlay/releases/download/v3.1.6.2/s6-overlay-x86_64.tar.xz /tmp
RUN tar -C / -Jxpf /tmp/s6-overlay-noarch.tar.xz && \
    tar -C / -Jxpf /tmp/s6-overlay-x86_64.tar.xz && \
    rm /tmp/s6-overlay-*.tar.xz

### Set port parameters. / 设置端口参数。
ENV DISPLAY=:1 \
    VNC_PORT=5901 \
    NO_VNC_PORT=6901 \
    CDP_PORT=9222 \
    NGINX_PORT=9000
EXPOSE $VNC_PORT $NO_VNC_PORT $CDP_PORT $NGINX_PORT 49983

### X11 environment. / X11 环境。
ENV VNC_COL_DEPTH=24 \
    VNC_RESOLUTION=1920x1080

### Create user and grant passwordless sudo. / 创建用户并授予免密 sudo。
RUN useradd --shell /bin/bash --create-home user && \
    echo "user ALL=(ALL) NOPASSWD:ALL" >> /etc/sudoers

### Copy nginx config and s6 services, then fix permissions. / 复制 nginx 配置和 s6 服务，并修复权限。
COPY template/nginx/ /etc/nginx/
COPY template/s6-services/ /etc/s6-overlay/s6-rc.d/
RUN chmod +x /etc/s6-overlay/s6-rc.d/*/run

COPY --from=ccr.ccs.tencentyun.com/ags-image/envd:v0.2.11 --chmod=755 /usr/bin/envd /usr/bin/envd


ENTRYPOINT ["/init"]
