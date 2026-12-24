# Adapted from E2B Code Interpreter (Apache-2.0) for AGS dependencies and service startup.
FROM python:3.12-trixie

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

COPY --from=ccr.ccs.tencentyun.com/ags-image/envd:v0.2.11 --chmod=755 /usr/bin/envd /usr/bin/envd

ARG S6_OVERLAY_VERSION=3.2.1.0
ADD https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-noarch.tar.xz /tmp
ADD https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-x86_64.tar.xz /tmp
RUN tar -C / -Jxpf /tmp/s6-overlay-noarch.tar.xz && \
    tar -C / -Jxpf /tmp/s6-overlay-x86_64.tar.xz && \
    rm /tmp/s6-overlay-*.tar.xz

COPY template/s6-services/ /etc/s6-overlay/s6-rc.d/
RUN chmod +x /etc/s6-overlay/s6-rc.d/*/run

ARG USER=user
RUN useradd --shell /bin/bash --create-home $USER && \
    echo "${USER} ALL=(ALL) NOPASSWD:ALL" >> /etc/sudoers

EXPOSE 49983 49999

ENTRYPOINT ["/init"]
