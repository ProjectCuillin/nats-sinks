# Local Admin Console Demo

This directory contains a local-only, fixture-backed demonstration container
for the optional nats-sinks Local Admin Console.

The container is intended for maintainer and developer evaluation. It uses
synthetic configuration, starts a local synthetic metrics backend, creates a
local demo Security/Admin user, serves the prebuilt React assets from the same
local API origin, and does not connect to NATS or any sink destination.

Run the maintained smoke helper from the repository root:

```bash
python scripts/run-console-demo-container-smoke.py
```

To keep the console running for manual inspection:

```bash
python scripts/run-console-demo-container-smoke.py --keep-running
```

Open the URL printed by the helper and sign in with the demo credentials below.
The synthetic backend writes changing aggregate metrics inside the container,
so the Overview, Flows, Metrics, Alerts, DLQ, Reports, and Audit pages show
movement without using real NATS messages, payloads, subjects, credentials, or
destination services.

The helper publishes the container port only on the host loopback address. The
container binds internally to `0.0.0.0` because Docker bridge networking cannot
normally publish a process that binds only to the container loopback interface.
The host exposure remains `127.0.0.1`.

Default local demo credentials:

- username: `admin`
- password: `nats-sinks-local-demo-only`

Override the password through `NATS_SINKS_CONSOLE_DEMO_PASSWORD` when running
the helper. The password is for the disposable local demo database only and
must not be reused elsewhere.

The dynamic metrics backend is enabled by default. To slow it down:

```bash
NATS_SINKS_CONSOLE_DEMO_DYNAMIC_INTERVAL_SECONDS=2 \
  python scripts/run-console-demo-container-smoke.py --keep-running
```

To use the static metrics fixture instead:

```bash
NATS_SINKS_CONSOLE_DEMO_DYNAMIC=false \
  python scripts/run-console-demo-container-smoke.py --keep-running
```
