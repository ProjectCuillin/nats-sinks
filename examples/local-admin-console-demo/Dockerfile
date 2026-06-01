# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>

FROM container-registry.oracle.com/os/oraclelinux:9-slim-fips

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/var/lib/nats-sinks-console-demo \
    TMPDIR=/tmp

LABEL org.opencontainers.image.title="nats-sinks Local Admin Console demo" \
      org.opencontainers.image.description="Local-only, fixture-backed nats-sinks Local Admin Console demo image." \
      org.opencontainers.image.source="https://github.com/ProjectCuillin/nats-sinks" \
      org.opencontainers.image.documentation="https://nats-sinks.readthedocs.io/en/latest/local-admin-console/" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.vendor="ProjectCuillin" \
      org.opencontainers.image.base.name="container-registry.oracle.com/os/oraclelinux:9-slim-fips"

WORKDIR /opt/nats-sinks

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY web/console/dist ./web/console/dist
COPY examples/local-admin-console-demo/fixtures ./demo/fixtures
COPY examples/local-admin-console-demo/synthetic-flow-backend.py ./demo/synthetic-flow-backend.py
COPY examples/local-admin-console-demo/console-demo-entrypoint.sh /usr/local/bin/nats-sinks-console-demo

RUN microdnf install -y --setopt=install_weak_deps=0 python3.11 python3.11-pip shadow-utils ca-certificates \
    && microdnf clean all \
    && rm -rf /var/cache/dnf /var/cache/yum /root/.cache \
    && python3.11 -m pip install --no-cache-dir ".[console]" \
    && python3.11 -m pip check \
    && groupadd --gid 10001 nats-sinks \
    && useradd --uid 10001 --gid 10001 --home-dir /var/lib/nats-sinks-console-demo --shell /sbin/nologin --no-create-home nats-sinks \
    && mkdir -p /var/lib/nats-sinks-console-demo /tmp/nats-sinks-console-demo \
    && chown -R nats-sinks:nats-sinks /var/lib/nats-sinks-console-demo /tmp/nats-sinks-console-demo \
    && chmod 0755 /usr/local/bin/nats-sinks-console-demo \
    && chmod 0755 /opt/nats-sinks/demo/synthetic-flow-backend.py \
    && chmod -R go-w /opt/nats-sinks \
    && chmod 1777 /tmp

USER 10001:10001

EXPOSE 8765
VOLUME ["/var/lib/nats-sinks-console-demo"]

STOPSIGNAL SIGTERM
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python3.11 -c "import json, urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8765/api/v1/healthz', timeout=2))['status'] == 'ok'"

ENTRYPOINT ["/usr/local/bin/nats-sinks-console-demo"]
