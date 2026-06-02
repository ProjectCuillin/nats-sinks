# nats-sinks Local Admin Console

This page is the phase-1 evaluation and design note for an optional local
administrator UI, tracked by
[GitHub issue #435](https://github.com/ProjectCuillin/nats-sinks/issues/435).
The working names are `nats-sinks Local Admin Console` and
`nats-sinks Console`.

The console is not a replacement for the CLI, metrics snapshot, observability
connectors, or delivery runner. It is a local operations console that an
administrator can choose to install and start beside a larger nats-sinks
deployment. Phase 1 is read-only for nats-sinks delivery state.

## Repository Findings

The current codebase already provides several safe building blocks:

| Area | Existing boundary | Console use |
| --- | --- | --- |
| Delivery semantics | [Commit Then ACK](commit-then-ack.md) documents commit-first, ACK-last, at-least-once processing. | The console must never alter ACK, NAK, replay, retry, DLQ, or sink-write behavior. |
| Configuration | [Configuration](configuration.md) uses bounded JSON parsing, duplicate-key rejection, typed models, and redacted effective config output. | The console can expose structured redacted config through a local API. |
| Metrics | [Metrics Snapshot And CLI](metrics.md) documents local JSON snapshots, atomic writes, schema validation, and `nats-sink-metrics`. | The console can read validated snapshots and build bounded local history. |
| Observability | [Observability](observability.md) keeps external sharing disabled by default and separate from delivery. | The console can inspect policy state and warn about external sharing. |
| NATS monitoring | [NATS Server Monitoring](nats-server-monitoring.md) is policy controlled and separate from the worker. | The console can show only approved monitoring snapshots when explicitly enabled. |
| Sink inventory | The docs and registry describe Oracle Database, Oracle MySQL, Oracle NoSQL Database, Oracle Coherence Community Edition, file, review package, spool, HTTP, OCI Object Storage, S3-compatible object storage, and experimental Palantir connector families. | The console graph and sink inventory can derive safe logical nodes from config. |

The main gaps are intentionally outside the current runtime:

- no local console API,
- no local console auth/session/audit store,
- no bounded metric-history store for charts,
- no console-specific static web application,
- no active runtime-status snapshot that captures the loaded config identity,
  process start time, sink names, route count, and metrics snapshot path.

If a runtime-status snapshot is added, it must be a generic local artifact. It
must not be UI-specific, must be disabled unless explicitly configured, must be
atomically written, and must never contain payloads, secrets, credentials,
wallet material, private keys, raw subjects, or destination identifiers beyond
safe redacted summaries.

## Product Scope

Phase 1 is an optional, local-first, read-only operations console:

- optional install and optional start,
- default bind address `127.0.0.1`,
- same-origin local API and static frontend,
- no external CDN, fonts, analytics, or telemetry,
- local authentication required,
- redacted config review,
- metrics review and bounded history,
- logical flow graph,
- sink inventory,
- local alert acknowledgement and local notes,
- DLQ summary only,
- observability policy inspection,
- audit log,
- redacted local reports.

Phase 1 may create console-local state such as users, sessions, audit entries,
metric history, local notes, and local alert acknowledgements. It must not
create delivery state or mutate nats-sinks runtime behavior.

## Explicit Phase-1 Non-Goals

Do not implement the following in phase 1:

- raw payload browser,
- secret reveal,
- live config editing,
- config apply or reload,
- service restart,
- sink pause or resume,
- manual ACK or NAK actions,
- DLQ replay,
- message replay,
- direct destination browsing,
- direct NATS administration,
- remote fleet management,
- external SSO,
- external telemetry from the console,
- non-local default exposure,
- unbounded raw subject labels.

The phase-2 research backlog is split into:

- [#442](https://github.com/ProjectCuillin/nats-sinks/issues/442) for config
  and service controls,
- [#444](https://github.com/ProjectCuillin/nats-sinks/issues/444) for replay
  and delivery controls,
- [#443](https://github.com/ProjectCuillin/nats-sinks/issues/443) for
  privileged integrations such as SSO, remote fleet operations, direct
  destination browsing, and raw data access.

## Architecture

The console must sit beside the delivery worker, not inside the delivery path.

```mermaid
flowchart LR
    subgraph Delivery["nats-sinks delivery runtime"]
        NATS["NATS JetStream"]
        Runner["JetStreamSinkRunner"]
        Sink["Configured sinks"]
        Metrics["metrics.json"]
        Status["runtime-status.json<br/>optional future artifact"]
        NATS --> Runner --> Sink
        Runner --> Metrics
        Runner -. optional .-> Status
    end

    Config["runtime config.json"]
    Policy["observability policy"]

    subgraph Console["optional local admin console"]
        API["local console API<br/>127.0.0.1 by default"]
        DB["console SQLite store<br/>users, sessions, audit, history"]
        SPA["bundled React / Blueprint UI"]
        API --> DB
        SPA --> API
    end

    Metrics --> API
    Status -. read-only .-> API
    Config --> API
    Policy --> API
```

Rules:

- the browser talks only to the local console API,
- the frontend never reads local files directly,
- the backend reads only documented local artifacts,
- console failures do not affect message processing,
- missing local artifacts render as `Unavailable`, `Unknown`, or `Stale`,
- metrics and status are observational only,
- the console never calls destination sink APIs or `sink.write_batch(...)`.

## Proposed Package Layout

The implementation should remain isolated:

```text
src/nats_sinks/console/
  api/
  auth/
  config.py
  database.py
  metrics.py
  redaction.py
  graph.py
  reports.py
  cli.py

web/console/
  package.json
  src/
  tests/
```

The Python package should expose a dedicated optional CLI such as
`nats-sink-console`. The existing `nats-sink` worker must not import console
dependencies during ordinary operation.

## Console Configuration

The console should use its own configuration file rather than overloading the
runtime sink configuration. A representative shape is:

```json
{
  "schema": "nats_sinks.console.config.v1",
  "enabled": true,
  "bind_host": "127.0.0.1",
  "port": 8765,
  "database_path": ".local/nats-sinks-console/console.db",
  "active_nats_sinks_config_path": ".local/nats-sinks/config.json",
  "runtime_status_snapshot_path": ".local/nats-sinks/runtime-status.json",
  "metrics_snapshot_path": ".local/nats-sinks/metrics.json",
  "metrics_poll_interval_seconds": 5,
  "metrics_history_retention_seconds": 86400,
  "metrics_stale_after_seconds": 60,
  "session_timeout_minutes": 30,
  "classification": {
    "framework": "country",
    "country_code": "NL",
    "generic_level": "SECRET",
    "display_text_override": null,
    "nominal_data": true,
    "tlp": "TLP:AMBER",
    "handling": ["NL EYES ONLY"],
    "releasability": ["NATO", "EU"],
    "placements": ["top", "bottom"],
    "environment_name": "LOCAL DEV",
    "system_name": "nats-sinks",
    "foreground_color_override": null,
    "background_color_override": null,
    "border_color_override": null,
    "catalog_path": null,
    "fail_closed_on_invalid": true
  }
}
```

The active console banner is selected at startup with this precedence:

1. `nats-sink-console serve` CLI flags,
2. `NATS_SINKS_CONSOLE_CLASSIFICATION_*` environment variables,
3. the console config file,
4. the fail-closed fallback banner.

The legacy direct banner fields (`label`, `short_label`, and explicit colors)
remain accepted for local demo compatibility, but production deployments should
prefer the catalog-backed `framework`, `country_code`, and `generic_level`
fields. Invalid configuration must fail closed. Invalid or missing
classification configuration renders `CLASSIFICATION NOT CONFIGURED` with
high-visibility styling.

Useful startup overrides include:

```bash
nats-sink-console serve \
  --config console.json \
  --classification-framework country \
  --classification-country NL \
  --classification-generic SECRET \
  --classification-nominal-data \
  --classification-tlp TLP:AMBER \
  --classification-handling "NL EYES ONLY" \
  --classification-rel-to NATO,EU
```

The equivalent environment variables are prefixed with
`NATS_SINKS_CONSOLE_CLASSIFICATION_`, for example
`NATS_SINKS_CONSOLE_CLASSIFICATION_COUNTRY=NL`,
`NATS_SINKS_CONSOLE_CLASSIFICATION_GENERIC=SECRET`, and
`NATS_SINKS_CONSOLE_CLASSIFICATION_TLP=TLP:AMBER`.

## Current Phase-1 Backend Slice

The first phase-1 implementation slices add an optional local API boundary,
console configuration, local authentication, session handling, role checks,
SQLite state, and audit logging. The console remains opt-in: ordinary
`nats-sink run` does not start the console and does not import console web or
authentication dependencies.

The current commands are:

```bash
pip install "nats-sinks[console]"
nats-sink-console check-config --config console.json
nats-sink-console user create-admin --config console.json --username admin
nats-sink-console serve --config console.json
```

For local automation, the initial password can be supplied through an
environment variable so it is not echoed to the terminal:

```bash
NATS_SINKS_CONSOLE_INITIAL_PASSWORD='replace-with-local-secret' \
  nats-sink-console user create-admin \
    --config console.json \
    --username admin \
    --password-env NATS_SINKS_CONSOLE_INITIAL_PASSWORD
```

The initial local API is served under `/api/v1` and includes:

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/healthz` | Minimal local health response with read-only and delivery-control flags. |
| `GET /api/v1/bootstrap` | UI bootstrap metadata, classification banner details, and phase status. |
| `GET /api/v1/classification/banner` | Safe active banner metadata for pre-login, error pages, and app-shell rendering. |
| `GET /api/v1/classification` | Backward-compatible wrapper around the safe active banner metadata. |
| `GET /api/v1/classification/active` | Authenticated active banner profile and startup-change model. |
| `GET /api/v1/classification/catalog` | Security/Admin catalog review endpoint. |
| `GET /api/v1/config/public` | Bounded console configuration metadata for local diagnostics. |
| `POST /api/v1/auth/login` | Local username/password login with HttpOnly session cookie and CSRF token. |
| `POST /api/v1/auth/logout` | Local logout and session-cookie clearing. |
| `POST /api/v1/auth/lock` | Lock the current local session. |
| `POST /api/v1/auth/unlock` | Unlock the current session after password verification. |
| `POST /api/v1/auth/change-password` | Change the current user's local password. |
| `GET /api/v1/session` | Current authenticated user, role, lock state, and expiry. |
| `GET /api/v1/audit` | Security/Admin audit review. |
| `GET /api/v1/admin/users` | Security/Admin local user inventory. |
| `POST /api/v1/admin/users` | Security/Admin local user creation. |
| `POST /api/v1/admin/users/{user_id}/disable` | Security/Admin local user disable. |

The first read-only data adapters add authenticated local API endpoints for
the pages that need safe runtime evidence:

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/status` | Console status, config status, metrics status, and delivery-control flags. |
| `GET /api/v1/config/active` | Structured redacted runtime config, fingerprints, and source file name. |
| `GET /api/v1/metrics/current` | Current validated metrics snapshot, with stale, unavailable, and invalid states. |
| `GET /api/v1/metrics/history` | Bounded local metric history stored in the console SQLite database. |
| `GET /api/v1/metrics/descriptions` | Help text for known aggregate metrics. |
| `GET /api/v1/flows/graph` | Deterministic logical graph model derived from config, not live delivery state. |
| `GET /api/v1/sinks` | Redacted sink inventory with durable-success and idempotency summaries. |
| `GET /api/v1/alerts` | Console-local alerts derived from safe aggregate metrics and local artifact state. |
| `GET /api/v1/dlq/summary` | Sanitized DLQ counters and replay-disabled status. |
| `GET /api/v1/observability/policy` | Conservative observability policy summary and sharing warnings. |
| `GET /api/v1/reports/operational-snapshot` | Redacted operational snapshot report with classification banner metadata. |
| `GET /api/v1/reports/config` | Redacted active-configuration report with classification banner metadata. |
| `GET /api/v1/reports/metrics` | Current-metrics and bounded-history report with classification banner metadata. |
| `GET /api/v1/reports/alerts` | Console-local alert report with classification banner metadata. |
| `GET /api/v1/reports/sinks` | Sink-inventory report with classification banner metadata. |
| `GET /api/v1/reports/dlq` | Sanitized DLQ summary report with classification banner metadata. |
| `GET /api/v1/reports/audit` | Security/Admin audit report with classification banner metadata. |
| `POST /api/v1/alerts/{alert_id}/ack` | Operator/Admin local alert acknowledgement, recorded in audit. |
| `POST /api/v1/alerts/{alert_id}/notes` | Operator/Admin local alert note, recorded in audit. |

These endpoints are observational only. They never connect to NATS, never open
destination clients, never call sink APIs, and never influence ACK, NAK, retry,
replay, DLQ, or commit behavior.

The authentication store uses a local SQLite database whose path is configured
in the console configuration. Passwords are hashed with Argon2id through the
optional `console` extra, sessions use HttpOnly SameSite cookies, state-changing
endpoints require CSRF tokens, repeated failed logins are throttled, and
security-relevant activity is recorded in the local audit table. The current
React/Blueprint frontend consumes these endpoints through same-origin API calls.
The demo container and runbook are tracked separately by issue
[#441](https://github.com/ProjectCuillin/nats-sinks/issues/441).

## Security Model

Phase 1 requires local authentication. Anonymous dashboard access is not
allowed. A minimal unauthenticated health endpoint and static assets are
acceptable when they expose no sensitive data.

Required controls:

- first-run local Security/Admin user creation through a CLI,
- secure password hashing through an optional dependency,
- HttpOnly and SameSite session cookies,
- CSRF protection on state-changing endpoints,
- session expiration,
- lock/unlock support,
- account lockout or throttling after repeated failed login attempts,
- roles: Viewer, Operator, Security/Admin,
- owner-only database permissions where practical,
- strict Content-Security-Policy,
- frame protection through `X-Frame-Options` or `frame-ancestors`,
- `no-store` cache headers for authenticated API responses,
- audit logging for security-relevant actions.

The console must never expose secrets, tokens, passwords, private keys, full
connection strings, wallet paths or material, decrypted payloads, raw payload
bodies, raw secret values, sensitive subjects, raw classification metadata, or
full destination identifiers by default.

Security tests must include sentinel strings such as
`SECRET_SENTINEL_PASSWORD`, `SECRET_SENTINEL_TOKEN`,
`SECRET_SENTINEL_PRIVATE_KEY`, `SECRET_SENTINEL_PAYLOAD`, and
`SECRET_SENTINEL_DSN` and prove that they do not appear in API responses,
reports, audit entries, logs, or rendered UI output.

## Classification Banners

The console display classification banner is separate from message-level
classification or security labels in nats-sinks metadata.

The console ships a local JSON classification catalog seed as packaged data.
The seed normalizes local and framework labels to generic levels such as
`PUBLIC_OR_UNCLASSIFIED`, `CONTROLLED_UNCLASSIFIED`, `RESTRICTED`,
`CONFIDENTIAL`, `SECRET`, `TOP_SECRET`, and `TOP_SECRET_SPECIAL`. The catalog
also contains `NOMINAL_DATA` and `TLP` overlays. `NOMINAL_DATA` is a
personal/identifiable-person data overlay, not a national-security
classification. TLP is a sharing-control overlay, not a formal security
classification.

The catalog colors are UI defaults. Deployment authorities may override colors
at startup after validating local policy and contrast. Runtime API responses do
not include `sourceRefs`, raw payloads, raw subjects, secrets, or internal
catalog file paths.

Top and bottom banners must render on:

- login,
- first-run setup,
- authenticated pages,
- modal dialogs,
- full-screen graph mode,
- printable or exported reports,
- error pages.

Banner content and colors are deployment policy. The console must not hard-code
classification color conventions.

Examples:

| Selection | Derived display text |
| --- | --- |
| `country` + `US` + `SECRET` | `SECRET` |
| `country` + `GB` + `CONTROLLED_UNCLASSIFIED` | `OFFICIAL-SENSITIVE` |
| `country` + `NL` + `SECRET` | `STAATSGEHEIM GEHEIM` |
| `country` + `UA` + `SECRET` | `ЦІЛКОМ ТАЄМНО` |
| `NATO` + `SECRET` | `NATO SECRET` |
| `EU` + `SECRET` | `SECRET UE / EU SECRET` |

If `nominal_data` is true, the UI shows the local personal-data badge, such as
`Persoonsgegevens` for Netherlands profiles. If `tlp` is configured, the UI
shows a secondary TLP badge such as `TLP:AMBER`.

## API Model

The local API should use a versioned prefix such as `/api/v1`. Suggested
endpoints:

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/healthz` | Minimal health, no sensitive data. |
| `GET /api/v1/bootstrap` | Safe first-run and UI bootstrap state. |
| `GET /api/v1/classification/banner` | Public safe active banner response for pre-login rendering. |
| `GET /api/v1/classification/active` | Authenticated active banner profile. |
| `GET /api/v1/classification/catalog` | Security/Admin catalog review. |
| `POST /api/v1/auth/login` | Login with local credentials. |
| `POST /api/v1/auth/logout` | Logout current session. |
| `POST /api/v1/auth/lock` | Lock current session. |
| `POST /api/v1/auth/unlock` | Unlock current session. |
| `GET /api/v1/session` | Current user, role, and session state. |
| `GET /api/v1/status` | Console status and safe runtime-status summary. |
| `GET /api/v1/classification` | Backward-compatible classification banner wrapper. |
| `GET /api/v1/config/active` | Structured and redacted active config. |
| `GET /api/v1/config/drift` | Disk versus active fingerprint status where known. |
| `GET /api/v1/metrics/current` | Current validated metrics snapshot summary. |
| `GET /api/v1/metrics/history` | Bounded local metric history. |
| `GET /api/v1/metrics/descriptions` | Metric help text. |
| `GET /api/v1/flows/graph` | Logical graph model. |
| `GET /api/v1/sinks` | Sink inventory. |
| `GET /api/v1/alerts` | Console-local alerts. |
| `POST /api/v1/alerts/{alert_id}/ack` | Operator/Admin local acknowledgement. |
| `POST /api/v1/alerts/{alert_id}/notes` | Operator/Admin local note. |
| `GET /api/v1/dlq/summary` | Sanitized DLQ summary. |
| `GET /api/v1/observability/policy` | Observability policy inspector. |
| `GET /api/v1/nats/monitoring` | Optional policy-approved NATS monitoring summary. |
| `GET /api/v1/audit` | Audit log search. |
| `GET /api/v1/reports/operational-snapshot` | Redacted operational report. |
| `GET /api/v1/reports/config` | Redacted config report. |
| `GET /api/v1/reports/metrics` | Metrics report. |
| `GET /api/v1/reports/alerts` | Alert report. |
| `GET /api/v1/reports/audit` | Audit report. |
| `GET /api/v1/admin/users` | Security/Admin user list. |
| `POST /api/v1/admin/users` | Security/Admin create user. |
| `PATCH /api/v1/admin/users/{user_id}` | Security/Admin update user. |
| `POST /api/v1/admin/users/{user_id}/disable` | Security/Admin disable user. |
| `POST /api/v1/admin/users/{user_id}/change-password` | Password change flow. |

All state-changing endpoints require authentication, role authorization, CSRF
protection, validation, and audit logging.

## UI Model

The frontend should use React, TypeScript, Vite or an equivalent local build
tool, and the open-source Palantir Blueprint React framework. The intended
visual direction is a serious dark mission-operations and data-pipeline console
without proprietary Palantir branding, proprietary assets, or cloned screens.

The frontend workspace lives under `web/console/`. It is intentionally separate
from the Python package and is not imported by ordinary `nats-sink` runtime
code. Node.js is needed only when developing, building, or browser-testing the
optional console frontend.

```bash
cd web/console
npm install
npm run build
npm run test:ui
```

`npm run build` runs TypeScript checks and creates local bundled static assets.
`npm run test:ui` runs Playwright browser tests against a loopback-only Vite
server with synthetic same-origin API fixtures. If Playwright has not installed
its browser binaries yet, run:

```bash
cd web/console
npx playwright install chromium
```

These frontend commands are intentionally separate from the normal Python test
suite so Node.js remains unnecessary for core runtime validation.

Production Python packages include the built console static assets under the
optional console package. When `static_assets_path` is omitted, the local
console API serves that packaged bundle from the same loopback origin as
`/api/v1`. Set `static_assets_path` only when developing the frontend locally
or when a deployment deliberately supplies a separately reviewed bundle.

The current phase-1 UI slice implements the authenticated dark app shell and
the main operational pages against the local API boundary:

- Overview cards for status, metrics freshness, config state, and read-only
  delivery controls.
- Interactive Flow graph view with logical/runtime/security/failure/fanout/
  observability modes, zoom/pan/fit controls, search and focus tools,
  operational graph nodes, live-styled traffic edges, DLQ highlighting, and a
  context-aware inspector panel.
- Sink inventory, metrics table, active-config review, alerts, DLQ summary,
  observability policy, security/classification, reports, audit, admin, and
  help pages.
- Operator/Admin local alert acknowledgement and local notes through
  CSRF-protected API calls. These are console-local audit events only and do
  not remediate delivery.
- Redacted report loading for operational snapshot, config, metrics, alerts,
  sinks, DLQ, and audit data. Reports include classification banner metadata,
  generation time, environment/system name, and the authenticated user when
  available.

Persistent layout:

- fixed top classification banner,
- header with app name, environment, service status, metrics freshness, active
  config fingerprint, current user and role, lock/logout controls,
- left navigation,
- main content area,
- optional right-side inspector drawer,
- fixed bottom classification banner.

Pages:

- Overview,
- Flows,
- Sinks,
- Metrics,
- Active Config,
- Alerts,
- DLQ,
- Observability Policy,
- Security / Classification,
- Reports,
- Audit Log,
- Admin,
- Help.

Primary status labels should use text as well as color:

- `HEALTHY`,
- `STALE`,
- `DEGRADED`,
- `FAILING`,
- `DISABLED`,
- `UNKNOWN`.

## Flow Graph

The Flow graph is the main operator view for understanding how data moves
through a local nats-sinks deployment. It is read-only: selecting graph objects,
changing graph modes, pausing UI refresh, or focusing paths does not ACK, NAK,
replay, pause, resume, restart, or mutate delivery state.

The current implementation uses a bundled React/TypeScript graph canvas based
on `@xyflow/react` with ELK layered layout. The graph is laid out left to right
and shows the logical flow from NATS JetStream through nats-sinks runtime
stages to configured sinks and observability outputs:

- NATS server or connection,
- JetStream stream,
- durable consumer,
- runner,
- envelope normalization,
- optional authenticity gate,
- optional payload encryption,
- classification or security-label policy,
- pre-sink policy,
- size policy,
- priority lanes,
- route selector,
- fanout sink,
- individual sink instances,
- durable destinations,
- DLQ path,
- metrics snapshot,
- observability export,
- optional NATS monitoring.

Graph modes are available from the floating toolbar:

- `Logical Flow` shows the full topology and relationship labels.
- `Runtime Health` emphasizes status and safe aggregate counters.
- `Failure / DLQ Path` highlights failed, retried, and DLQ paths while muting
  healthy paths.
- `Security / Custody Path` emphasizes authenticity, encryption, label policy,
  policy gates, and custody stages where configured.
- `Fanout / Routing View` emphasizes route selectors, fanout branches, sink
  branches, and redacted steering summaries.
- `Observability View` shows the metrics snapshot and observability export
  path and reminds operators that observability success is not delivery
  success.

Nodes use compact operational graph objects rather than static cards. Each
node can show an icon, label, type/subtitle, text status, safe aggregate count
or rate badge, failure/retry/DLQ indicators where known, and a stale/unknown
state where metrics are absent. Edges are directional graph links with compact
labels such as route names, fanout counts, policy outcomes, or message-rate
hints. Active edges can use subtle animated strokes or particles to show data
movement. These effects are disabled when the user pauses the graph, when an
edge has no traffic, or when the browser reports `prefers-reduced-motion`.

The toolbar provides:

- graph mode selection,
- node/sink/route search,
- status focus that dims non-matching graph objects instead of removing them,
- fit, zoom, clear-focus, and auto-layout controls,
- DLQ-path focus,
- layer/tools panel toggle,
- live or paused mode,
- edge-label toggle,
- traffic-animation toggle,
- compact-node toggle.

The graph canvas starts clean. The in-canvas tools panel is closed by default
and opens only when the operator selects `Tools`. Closing it keeps it closed
during refreshes, polling updates, graph-mode changes, and re-layouts unless a
local browser preference explicitly reopens it.

The in-canvas tools panel provides functional tabs:

- `Layers` de-emphasizes graph layers without changing nats-sinks behavior.
  The `Policy` layer is de-emphasized by default in `Runtime Health` so the
  main path stays readable. `Security / Custody Path` can emphasize policy and
  custody stages because that mode is explicitly about those controls.
- `Selection` summarizes the currently selected node or edge and provides
  read-only focus actions.
- `Search` locates nodes, sinks, routes, destinations, statuses, and edge
  steering labels.
- `Histogram` summarizes graph object counts by status and layer where data is
  available.
- `Info` explains the current mode and repeats that the console is read-only,
  metrics are observational only, and the UI does not ACK, NAK, replay,
  restart, mutate configuration, or mutate destinations.

Selecting a node or edge updates the right inspector and remains selected
across polling refreshes. If a selected object disappears from the latest graph
data, the inspector reports that the selected item is no longer present rather
than silently reverting to the overview.

Nodes are draggable in the browser canvas. Manual positions are preserved
across polling refreshes for the current graph, while `Auto layout` restores
the generated left-to-right layout. Layer toggles and status focus use visual
de-emphasis so the graph topology remains understandable.

The node inspector shows redacted configuration, upstream and downstream link
counts, safe metrics, recent status, and read-only focus/copy actions. The edge
inspector shows source and target, throughput, failure/retry/DLQ counters where
known, route or fanout steering metadata, fallback/DLQ behavior, policy notes,
and redacted steering configuration. Steering configuration explains why data
flows across a link, for example a subject-family route, fanout branch, sink
name, priority lane, policy gate, DLQ fallback, or safe destination family.
Warning status and warning counters are actionable: when safe warning details
are available, the inspector lists severity, title, reason, source, last-seen
time, related metric, and a safe next step. If detailed warning records are not
available, the inspector says so and identifies the safe derived reason, such
as stale metrics or a non-zero DLQ aggregate. Warning details never expose raw
payloads, secrets, raw unsafe subjects, or sensitive configuration values.

Edge labels use compact dark pills and are intentionally reduced when the graph
is dense or an object is de-emphasized. High-signal DLQ labels and selected
edge labels remain visible where practical.

The graph must not show raw payloads, secrets, full connection strings, private
keys, raw unsafe subjects, or unsafe destination identifiers. Raw subjects are
hidden by default. If a reviewed subject-family policy provides prepared
low-cardinality labels, the graph may show those labels. Otherwise it should
show redacted labels, subject-family labels, hashes, or `REDACTED`.

Known future improvements include richer edge bundling for very large graphs,
server-sent events or WebSocket streaming for lower-latency updates, advanced
graph clustering, and deeper metric series. These remain UI backlog items and
must preserve the phase-1 read-only boundary.

## Alerts And Reports

Alerts are console-local operational events. They must not remediate delivery
state automatically.

Candidate alert sources:

- metrics snapshot stale,
- no progress detected,
- DLQ count increasing,
- failure rate increasing,
- retries increasing,
- sink unavailable or failing where data exists,
- NATS disconnected where data exists,
- ACK errors,
- policy rejection increases,
- disk versus active config drift where detectable,
- observability export enabled,
- subject-aware metrics enabled,
- raw subject sharing enabled,
- console auth failures,
- local database permission problems,
- unsafe NATS monitoring configuration.

Reports should be local, redacted, and include classification banners:

- operational snapshot,
- redacted active config,
- metrics summary,
- alert history,
- sink inventory,
- DLQ summary,
- audit log.

## Testing Strategy

Normal Python tests must remain deterministic, offline, and independent of
Node.js. Console tests should be split so ordinary runtime checks do not need
frontend tooling.

Backend tests:

- config validation,
- invalid config fail-closed behavior,
- classification fallback,
- password hashing and verification,
- first admin creation,
- login success and failure,
- lockout or throttling,
- session timeout,
- role authorization,
- CSRF,
- audit logging,
- redaction,
- auth-required API behavior,
- metrics snapshot parsing,
- stale and invalid metrics handling,
- bounded history retention,
- graph model generation from fixture config,
- sink inventory extraction,
- observability policy inspection,
- alert derivation,
- reports with banners,
- no payload or secret leakage.

Frontend tests:

- Blueprint dark shell render,
- top and bottom classification banners on login and authenticated pages,
- navigation,
- login form,
- overview healthy/stale/unavailable states,
- graph nodes and edges from fixture API data,
- redacted config rendering,
- metrics charts and table from fixtures,
- Operator/Admin-only alert acknowledgement,
- Admin page hidden or blocked for Viewer,
- reports include classification labels,
- unauthorized API handling,
- no sentinel secret in rendered DOM.

The project standard for browser-level UI tests is Playwright. The frontend
scaffold issue should add a `web/console` test command that starts the bundled
local console API against temporary fixture files, drives the app through a real
browser context, and verifies the user-visible behavior. These tests should be
opt-in or isolated from ordinary Python unit tests so Node.js remains
unnecessary for the core runtime checks.

Browser tests should cover:

- first-run or seeded local admin login,
- top and bottom classification banners on every route,
- navigation between Overview, Flows, Sinks, Metrics, Active Config, Alerts,
  DLQ, Observability Policy, Audit Log, Admin, Reports, and Help,
- role-based page visibility and forbidden states,
- alert acknowledgement and audit evidence once alert APIs exist,
- report export actions with classification labels,
- stale, missing, and unavailable data states,
- keyboard focus on primary navigation and dialogs,
- no raw payload or sentinel secret strings in the rendered DOM.

Component-level frontend tests may use the React testing tooling selected by
the frontend scaffold, but browser/user-flow coverage should be treated as the
release evidence for the UI experience. Accessibility checks should include
keyboard navigation, visible focus, sufficient contrast in the dark Blueprint
theme, headings on data tables, and status text that does not rely only on
color.

Integration and demo tests:

- start the local API with a temporary database and fixture files,
- create an admin user,
- log in,
- view overview, config, metrics, graph, sinks, alerts, and reports,
- assert audit entries exist,
- assert sentinel secrets are absent,
- stop and clean up the local service.

## Local Demo Container Guidance

The fixture-backed local demo container is tracked by
[#441](https://github.com/ProjectCuillin/nats-sinks/issues/441). It is for
maintainer and developer evaluation only. It does not connect to NATS, Oracle
Database, Oracle MySQL Database, Oracle NoSQL Database, Oracle Coherence
Community Edition, HTTP endpoints, object stores, or any sink destination.
The dynamic synthetic backend extension is tracked by
[#465](https://github.com/ProjectCuillin/nats-sinks/issues/465).

### Start The Test UI

Run the maintained smoke helper from the repository root:

```bash
python scripts/run-console-demo-container-smoke.py
```

The helper:

- builds the frontend assets,
- builds a disposable Oracle Linux 9 slim FIPS based demo image,
- starts the container with the host port published on `127.0.0.1` only,
- creates a local demo Security/Admin user,
- starts a local synthetic metrics backend inside the container,
- verifies health, bootstrap, login, status, config, metrics, graph, sink,
  alert, report, audit, and static frontend entry-point behavior,
- verifies that the synthetic metrics backend is producing changing data,
- verifies sentinel secret strings are absent from API and report payloads,
- stops/removes the container and local demo image by default.

To keep the console running for manual browser inspection:

```bash
python scripts/run-console-demo-container-smoke.py --keep-running
```

The script prints the local URL when the container is ready. The disposable
demo credentials are:

- username: `admin`
- password: `nats-sinks-local-demo-only`

Set `NATS_SINKS_CONSOLE_DEMO_PASSWORD` before running the helper to override
the local demo password. Do not reuse this password anywhere else.

When the container is kept running, open the printed `http://127.0.0.1:<port>`
URL in a browser and sign in with the demo credentials. The Overview, Flows,
Metrics, Alerts, DLQ, Reports, and Audit pages will show local synthetic data.
The frontend refreshes the active page periodically, so counters and metric
history move while the demo is running.

### Synthetic Backend Behavior

The demo backend is local to the container. It writes a bounded metrics
snapshot to `/var/lib/nats-sinks-console-demo/metrics.json` once per second by
default. The console API reads that file through the same safe metrics adapter
used by the normal phase-1 console path.

The generated data is deliberately synthetic:

- aggregate message counters increase over time,
- batch duration observations vary within small bounded values,
- local warning conditions such as DLQ, policy rejection, and ACK/sink error
  counters appear as safe aggregate signals,
- the flow graph maps those aggregate signals into node statuses such as
  `HEALTHY`, `WARNING`, or `STALE`,
- no payloads, subjects, credentials, destination identities, classified data,
  or real service details are generated.

You can tune the interval for local review:

```bash
NATS_SINKS_CONSOLE_DEMO_DYNAMIC_INTERVAL_SECONDS=2 \
  python scripts/run-console-demo-container-smoke.py --keep-running
```

To disable dynamic metrics and use the static fixture snapshot instead:

```bash
NATS_SINKS_CONSOLE_DEMO_DYNAMIC=false \
  python scripts/run-console-demo-container-smoke.py --keep-running
```

Docker bridge networking requires the server inside the container to listen on
the container interface, so the demo config sets `bind_host` to `0.0.0.0` and
requires explicit `allow_non_loopback_bind`. The smoke helper still publishes
the container port only to the host loopback address:

```text
127.0.0.1:<host-port>:8765
```

The demo must work without internet access after assets are built and must not
require live NATS, Oracle Database, Oracle MySQL, Oracle NoSQL Database, Oracle
Coherence Community Edition, or cloud services.

## Implementation Backlog

The research split the implementation into these issues:

| Issue | Scope |
| --- | --- |
| [#437](https://github.com/ProjectCuillin/nats-sinks/issues/437) | Completed backend skeleton, console config, CLI, health/bootstrap/classification endpoints. |
| [#436](https://github.com/ProjectCuillin/nats-sinks/issues/436) | Local auth, sessions, roles, password handling, SQLite state, audit logging. |
| [#438](https://github.com/ProjectCuillin/nats-sinks/issues/438) | Completed safe adapters for metrics, history, redacted config, graph, sinks, alerts, DLQ, observability, reports. |
| [#439](https://github.com/ProjectCuillin/nats-sinks/issues/439) | React/TypeScript/Blueprint frontend scaffold, app shell, and Playwright browser-test foundation. |
| [#440](https://github.com/ProjectCuillin/nats-sinks/issues/440) | Phase-1 pages, graph, reports, alerts, audit, admin views. |
| [#441](https://github.com/ProjectCuillin/nats-sinks/issues/441) | Local demo container and operator runbook. |
| [#465](https://github.com/ProjectCuillin/nats-sinks/issues/465) | Dynamic synthetic data for the local demo UI. |

## Definition Of Done For Phase 1 MVP

The MVP is complete only when:

- the console is optional and disabled unless explicitly started,
- local login and roles work,
- top and bottom classification banners are always visible,
- overview shows fixture-backed or real local status safely,
- active config is redacted,
- metrics current/history views work,
- flow graph renders the logical pipeline,
- sink inventory renders configured sinks,
- alerts support local acknowledgement and audit,
- DLQ page is summary-only,
- observability policy page shows warnings,
- audit log records security-relevant actions,
- reports export redacted data with classification banners,
- no raw payloads or secrets appear in API, UI, reports, audit, or logs,
- existing commit-then-ACK and observability tests still pass,
- backend and frontend tests cover security-critical behavior,
- documentation explains how to run, disable, and safely operate the console.
