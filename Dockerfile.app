FROM python:3.12-slim

ARG DOCKER_CLI_VERSION=28.2.2
ARG TARGETARCH

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       git curl ca-certificates tar \
    && rm -rf /var/lib/apt/lists/*

RUN case "${TARGETARCH}" in \
       arm64) docker_arch="aarch64" ;; \
       amd64) docker_arch="x86_64" ;; \
       *) echo "Unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
    && curl -fsSL "https://download.docker.com/linux/static/stable/${docker_arch}/docker-${DOCKER_CLI_VERSION}.tgz" -o /tmp/docker.tgz \
    && tar -xzf /tmp/docker.tgz -C /tmp \
    && mv /tmp/docker/docker /usr/local/bin/docker \
    && chmod +x /usr/local/bin/docker \
    && rm -rf /tmp/docker /tmp/docker.tgz

WORKDIR /workspace/repo

COPY pyproject.toml README.md config.example.json Dockerfile.sandbox ./
COPY ductor_bot ./ductor_bot

RUN python -m pip install --upgrade pip \
    && python -m pip install -e .

CMD ["python", "-m", "ductor_bot"]
