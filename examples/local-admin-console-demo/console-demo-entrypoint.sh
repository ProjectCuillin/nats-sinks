#!/usr/bin/env sh
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
set -eu

CONFIG_PATH="/opt/nats-sinks/demo/fixtures/console.json"
DATABASE_PATH="/var/lib/nats-sinks-console-demo/console.db"
METRICS_PATH="/var/lib/nats-sinks-console-demo/metrics.json"
PASSWORD_ENV_NAME="NATS_SINKS_CONSOLE_DEMO_PASSWORD"

if [ -z "${NATS_SINKS_CONSOLE_DEMO_PASSWORD:-}" ]; then
  NATS_SINKS_CONSOLE_DEMO_PASSWORD="nats-sinks-local-demo-only"
  export NATS_SINKS_CONSOLE_DEMO_PASSWORD
fi

if [ ! -f "${DATABASE_PATH}" ]; then
  nats-sink-console user create-admin \
    --config "${CONFIG_PATH}" \
    --username "${NATS_SINKS_CONSOLE_DEMO_ADMIN:-admin}" \
    --password-env "${PASSWORD_ENV_NAME}" >/tmp/nats-sinks-console-demo/admin-created.out
fi

if [ "${NATS_SINKS_CONSOLE_DEMO_DYNAMIC:-true}" = "false" ]; then
  cp /opt/nats-sinks/demo/fixtures/metrics.json "${METRICS_PATH}"
else
  python3.11 /opt/nats-sinks/demo/synthetic-flow-backend.py \
    --output "${METRICS_PATH}" \
    --interval-seconds "${NATS_SINKS_CONSOLE_DEMO_DYNAMIC_INTERVAL_SECONDS:-1}" &
fi

exec nats-sink-console serve --config "${CONFIG_PATH}"
