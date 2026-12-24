# Adapted from E2B Code Interpreter (Apache-2.0) for AGS dependencies and service startup.
FROM python:3.12-trixie

ARG DEBIAN_FRONTEND=noninteractive

USER root
WORKDIR /root

ENV PIP_DEFAULT_TIMEOUT=100 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    JUPYTER_CONFIG_PATH=/root/.jupyter \
    IPYTHON_CONFIG_PATH=/root/.ipython \
    SERVER_PATH=/root/.server \
    JAVA_HOME=/usr/lib/jvm/java-25-openjdk-amd64 \
    IJAVA_VERSION=1.3.0 \
    DENO_INSTALL=/opt/deno \
    DENO_VERSION=v2.9.10 \
    R_VERSION=4.5.*

RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive DEBCONF_NOWARNINGS=yes apt-get install -y \
    build-essential \
    curl \
    git \
    gnupg \
    util-linux \
    jq \
    sudo \
    unzip \
    wget \
    fonts-noto-cjk \
    ca-certificates

RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive DEBCONF_NOWARNINGS=yes apt-get install -y nodejs

COPY template/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
RUN ipython kernel install --name 'python3' --user

RUN sudo gpg --keyserver keyserver.ubuntu.com --recv-key 95C0FAF38DB3CCAD0C080A7BDC78B2DDEABC47B7 && \
    sudo gpg --armor --export 95C0FAF38DB3CCAD0C080A7BDC78B2DDEABC47B7 | sudo tee /etc/apt/trusted.gpg.d/cran_debian_key.asc && \
    echo "deb https://cloud.r-project.org/bin/linux/debian trixie-cran40/" | sudo tee /etc/apt/sources.list.d/cran.list
RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive DEBCONF_NOWARNINGS=yes apt-get install -y \
    r-base=${R_VERSION} \
    r-base-dev
RUN R -e "install.packages('IRkernel', repos='https://cloud.r-project.org')" && \
    R -e "IRkernel::installspec(user = FALSE, name = 'r', displayname = 'R')"

ENV NODE_PATH=/usr/lib/node_modules
ARG IJAVASCRIPT_COMMIT=79cb7d56dcfe0df9ff55eff0ca4dc920a6dcc361
RUN npm install -g --unsafe-perm "git+https://github.com/e2b-dev/ijavascript.git#${IJAVASCRIPT_COMMIT}"
RUN ijsinstall --install=global
RUN chmod -R 777 /usr/lib/node_modules && \
    chmod 777 /usr/bin

RUN curl -fsSL https://deno.land/install.sh | sh -s ${DENO_VERSION} && \
    ln -s "$DENO_INSTALL/bin/deno" /usr/bin/deno && \
    deno jupyter --unstable --install
COPY template/deno.json .local/share/jupyter/kernels/deno/kernel.json

RUN pip install bash_kernel==0.10.0
RUN python -m bash_kernel.install

RUN apt-get update &&\
    apt-get install -y openjdk-25-jdk &&\
    wget https://github.com/SpencerPark/IJava/releases/download/v${IJAVA_VERSION}/ijava-${IJAVA_VERSION}.zip && \
    unzip ijava-${IJAVA_VERSION}.zip && \
    python install.py --sys-prefix

COPY template/server .server
RUN python -m venv .server/.venv
RUN .server/.venv/bin/pip install --no-cache-dir -r .server/requirements.txt

COPY template/matplotlibrc .config/matplotlib/.matplotlibrc
COPY template/jupyter_server_config.py .jupyter/
RUN mkdir -p .ipython/profile_default/startup
COPY template/ipython_kernel_config.py .ipython/profile_default/
COPY template/startup_scripts .ipython/profile_default/startup

RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive DEBCONF_NOWARNINGS=yes apt-get install -y --no-install-recommends golang && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

RUN sed -i "s@http://deb.debian.org/debian@http://mirrors.tencent.com/debian@g" /etc/apt/sources.list.d/debian.sources

ENV LANG=C.UTF-8 LC_ALL=C.UTF-8
ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

RUN apt-get update && \
    apt-get -y install --no-install-recommends \
        xvfb x11vnc \
        chromium \
        nginx \
        fonts-noto-cjk \
        websockify \
        vim \
        nano \
        htop \
        wget \
        curl \
        git \
        unzip \
        zip \
        jq \
        tree \
        tmux \
        net-tools \
        iputils-ping \
        dnsutils \
        procps \
        less \
        file \
        rsync \
        ssh \
        ncat \
    && rm -f /etc/ssh/ssh_host_*_key /etc/ssh/ssh_host_*_key.pub \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# noVNC's post-install script invokes adduser, which rejects a world-writable PATH.
RUN chmod 755 /usr/bin && \
    apt-get update && \
    apt-get -y install --no-install-recommends novnc python3-xlib chromium-driver && \
    chmod 777 /usr/bin && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    playwright \
    pyautogui \
    pillow \
    selenium \
    httpx \
    beautifulsoup4 \
    lxml \
    pydantic \
    anthropic \
    openai \
    langchain

ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1

ENV PUPPETEER_SKIP_CHROMIUM_DOWNLOAD=true \
    PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium

ARG NPM_PLAYWRIGHT_VERSION=1.61.1
ARG NPM_PUPPETEER_VERSION=24.43.1
ARG NPM_AXIOS_VERSION=1.18.1
ARG NPM_CHEERIO_VERSION=1.2.0
ARG NPM_ANTHROPIC_SDK_VERSION=0.106.0
ARG NPM_OPENAI_VERSION=6.45.0
ARG NPM_CLAUDE_CODE_VERSION=2.1.193
ARG NPM_CODEX_VERSION=0.142.2
ARG NPM_GEMINI_CLI_VERSION=0.49.0
RUN npm install -g \
    playwright@${NPM_PLAYWRIGHT_VERSION} \
    puppeteer@${NPM_PUPPETEER_VERSION} \
    axios@${NPM_AXIOS_VERSION} \
    cheerio@${NPM_CHEERIO_VERSION}
RUN npm install -g \
    @anthropic-ai/sdk@${NPM_ANTHROPIC_SDK_VERSION} \
    openai@${NPM_OPENAI_VERSION}
RUN npm install -g @anthropic-ai/claude-code@${NPM_CLAUDE_CODE_VERSION}
RUN npm install -g @openai/codex@${NPM_CODEX_VERSION}
RUN npm install -g @google/gemini-cli@${NPM_GEMINI_CLI_VERSION}

ARG S6_OVERLAY_VERSION=3.2.1.0
ADD https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-noarch.tar.xz /tmp
ADD https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-x86_64.tar.xz /tmp
RUN tar -C / -Jxpf /tmp/s6-overlay-noarch.tar.xz && \
    tar -C / -Jxpf /tmp/s6-overlay-x86_64.tar.xz && \
    rm /tmp/s6-overlay-*.tar.xz

ADD https://github.com/tsl0922/ttyd/releases/download/1.7.7/ttyd.x86_64 /usr/bin/ttyd
RUN chmod +x /usr/bin/ttyd

ARG CODE_SERVER_VERSION=4.126.0
RUN curl -fsSL https://code-server.dev/install.sh | sh -s -- --version ${CODE_SERVER_VERSION} && \
    rm -rf /root/.cache/code-server

ENV DISPLAY=:1 \
    VNC_PORT=5901 \
    NO_VNC_PORT=6901 \
    CDP_PORT=9222 \
    NGINX_PORT=9000 \
    VNC_COL_DEPTH=24 \
    VNC_RESOLUTION=1920x1080 \
    UVICORN_PORT=49999 \
    JUPYTER_PORT=8888 \
    VSCODE_PORT=8080 \
    TTYD_PORT=49984

EXPOSE 9000 49999 49983

ARG USER=user
RUN useradd --shell /bin/bash --create-home $USER && \
    echo "${USER} ALL=(ALL) NOPASSWD:ALL" >> /etc/sudoers

COPY template/nginx/ /etc/nginx/
COPY template/s6-services/ /etc/s6-overlay/s6-rc.d/
RUN chmod +x /etc/s6-overlay/s6-rc.d/*/run

COPY --from=ccr.ccs.tencentyun.com/ags-image/envd:v0.2.11 --chmod=755 /usr/bin/envd /usr/bin/envd
COPY template/bin/healthd.py /usr/bin/healthd.py


ENTRYPOINT ["/init"]
