# nats-sinks Local Admin Console Frontend

This workspace contains the optional phase-1 React/TypeScript frontend for the
local admin console. It is isolated from the Python runtime so ordinary
`nats-sinks` installation and unit tests do not require Node.js.

## Commands

```bash
npm install
npm run build
npm run test:ui
```

`npm run test:ui` uses Playwright and starts a loopback-only Vite server. If
Playwright has not installed its browser binaries yet, run:

```bash
npx playwright install chromium
```

The browser tests use synthetic API fixtures. They do not connect to NATS,
Oracle Database, Oracle MySQL Database, Oracle NoSQL Database, Oracle Coherence
Community Edition, HTTP endpoints, object stores, or any sink destination.

## Boundaries

- The frontend calls only same-origin `/api/v1` endpoints.
- No external CDN assets, external fonts, analytics, or telemetry are used.
- The phase-1 UI is read-only for delivery state.
- Fixtures deliberately include sentinel secret strings and tests verify that
  they are not rendered into the DOM.
