import { expect, test, type Page } from "@playwright/test";

const SENTINELS = [
  "SECRET_SENTINEL_PASSWORD",
  "SECRET_SENTINEL_TOKEN",
  "SECRET_SENTINEL_PRIVATE_KEY",
  "SECRET_SENTINEL_PAYLOAD",
  "SECRET_SENTINEL_DSN",
  "SECRET_SENTINEL_RAW_SUBJECT"
];

async function installApiFixtures(page: Page): Promise<void> {
  let authenticated = false;
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    const method = route.request().method();
    const payload = responseFor(path, method, authenticated);
    if (path === "/api/v1/auth/login" && method === "POST") {
      authenticated = true;
    }
    await route.fulfill({
      status: payload.status,
      contentType: "application/json",
      headers: payload.headers,
      body: JSON.stringify(payload.body)
    });
  });
}

test("renders login, banners, authenticated shell, and phase-1 navigation", async ({ page }) => {
  await installApiFixtures(page);
  await page.goto("/");

  await expect(page.getByTestId("classification-top")).toContainText("OFFICIAL-SENSITIVE");
  await expect(page.getByTestId("classification-bottom")).toContainText("OFFICIAL-SENSITIVE");
  await expect(page.getByRole("heading", { name: "nats-sinks Local Admin Console" })).toBeVisible();

  await page.getByLabel("Username").fill("admin");
  await page.getByLabel("Password").fill("local-only-password");
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page.getByText("nats-sinks Console")).toBeVisible();
  for (const label of [
    "Overview",
    "Flows",
    "Sinks",
    "Metrics",
    "Active Config",
    "Alerts",
    "DLQ",
    "Observability Policy",
    "Security / Classification",
    "Reports",
    "Audit Log",
    "Admin",
    "Help"
  ]) {
    await expect(page.getByRole("button", { name: label })).toBeVisible();
  }
});

test("handles unauthorized state without showing authenticated navigation", async ({ page }) => {
  await installApiFixtures(page);
  await page.goto("/");

  await expect(page.getByRole("button", { name: "Overview" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
});

test("does not render sentinel secret values from fixture API payloads", async ({ page }) => {
  await installApiFixtures(page);
  await page.goto("/");
  await page.getByLabel("Username").fill("admin");
  await page.getByLabel("Password").fill("local-only-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("button", { name: "Active Config" }).click();

  const rendered = await page.locator("body").innerText();
  for (const sentinel of SENTINELS) {
    expect(rendered).not.toContain(sentinel);
  }
  await expect(page.locator("pre")).toContainText("<redacted>");
});

test("renders phase-1 operational pages and records local alert actions", async ({ page }) => {
  await installApiFixtures(page);
  await page.goto("/");
  await page.getByLabel("Username").fill("admin");
  await page.getByLabel("Password").fill("local-only-password");
  await page.getByRole("button", { name: "Sign in" }).click();

  await page.getByRole("button", { name: "Flows" }).click();
  await expect(page.getByTestId("flow-graph-canvas")).toBeVisible();
  await expect(page.getByLabel("Graph mode")).toBeVisible();
  await expect(page.getByLabel("Locate node, sink, route")).toBeVisible();
  await expect(page.getByRole("button", { name: "Fit", exact: true })).toBeVisible();
  await expect(page.getByTestId("flow-node-nats")).toContainText("NATS inflow");
  await expect(page.getByTestId("flow-node-sink:oracle_orders")).toContainText("oracle_orders");
  await expect(page.getByTestId("flow-node-dlq")).toContainText("dead-letter");
  await page.getByRole("button", { name: "NATS inflow" }).click();
  await expect(page.getByRole("heading", { name: "NATS inflow" })).toBeVisible();
  await page.getByLabel("Locate node, sink, route").fill("oracle_orders");
  await page.getByRole("button", { name: "Find" }).click();
  await expect(page.getByRole("heading", { name: "oracle_orders" })).toBeVisible();
  await page.getByRole("button", { name: "orders route" }).last().click({ force: true });
  await expect(page.getByRole("heading", { name: /fanout to oracle_orders/i })).toBeVisible();
  await expect(page.getByText("Steering Config")).toBeVisible();
  await page.getByLabel("Locate node, sink, route").fill("dead-letter");
  await page.getByRole("button", { name: "Find" }).click();
  await expect(page.getByRole("heading", { name: "dead-letter" })).toBeVisible();
  await page.getByLabel("Graph mode").selectOption("Failure / DLQ Path");
  await page.getByRole("button", { name: "DLQ path" }).click();
  await page.getByLabel("Live").setChecked(false, { force: true });
  await expect(page.getByText("Paused")).toBeVisible();

  await page.getByRole("button", { name: "Sinks", exact: true }).click();
  await expect(page.getByText("oracle-primary")).toBeVisible();

  await page.getByRole("button", { name: "Metrics", exact: true }).click();
  await expect(page.getByRole("columnheader", { name: "name" })).toBeVisible();

  await page.getByRole("button", { name: "Alerts", exact: true }).click();
  await page.getByRole("button", { name: "Acknowledge locally" }).click();
  await page.getByRole("button", { name: "Add local note" }).click();

  await page.getByRole("button", { name: "Reports", exact: true }).click();
  await page.getByRole("button", { name: "Metrics Summary" }).click();
  await expect(page.locator("pre")).toContainText("metrics");
});

test("reduced-motion users get static flow edges", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await installApiFixtures(page);
  await page.goto("/");
  await page.getByLabel("Username").fill("admin");
  await page.getByLabel("Password").fill("local-only-password");
  await page.getByRole("button", { name: "Sign in" }).click();

  await page.getByRole("button", { name: "Flows" }).click();
  await expect(page.getByTestId("flow-graph-canvas")).toBeVisible();
  await expect(page.locator(".flow-edge-particle")).toHaveCount(0);
});

function responseFor(
  path: string,
  method: string,
  authenticated: boolean
): { status: number; body: unknown; headers?: Record<string, string> } {
  if (path === "/api/v1/bootstrap") {
    return { status: 200, body: bootstrapFixture() };
  }
  if (path === "/api/v1/session") {
    return {
      status: 200,
      body: authenticated
        ? { authenticated: true, locked: false, user: { username: "admin", role: "security_admin" } }
        : { authenticated: false, locked: false, user: null }
    };
  }
  if (path === "/api/v1/auth/login" && method === "POST") {
    return {
      status: 200,
      headers: { "x-csrf-token": "test-csrf-token" },
      body: {
        csrf_token: "test-csrf-token",
        session: {
          authenticated: true,
          locked: false,
          user: { username: "admin", role: "security_admin" }
        }
      }
    };
  }
  if (path.startsWith("/api/v1/alerts/") && method === "POST") {
    return {
      status: 200,
      body: {
        schema: "nats_sinks.console.alert_action.v1",
        status: "recorded",
        note_recorded: path.endsWith("/notes")
      }
    };
  }
  if (!authenticated) {
    return { status: 401, body: { error: "unauthorized", message: "Authentication is required." } };
  }
  return { status: 200, body: endpointFixture(path) };
}

function bootstrapFixture(): unknown {
  return {
    version: "0.4.3",
    phase: "phase-1-frontend-scaffold",
    read_only: true,
    delivery_controls_enabled: false,
    classification: {
      banner: {
        label: "OFFICIAL-SENSITIVE",
        short_label: "OS",
        caveat: "TRAINING DATA ONLY",
        releasability: "LOCAL",
        environment_name: "LOCAL DEV",
        system_name: "nats-sinks",
        foreground_color: "#ffffff",
        background_color: "#5c0000",
        border_color: "#ff7373",
        warning_text: "Handle according to local policy"
      }
    }
  };
}

function endpointFixture(path: string): unknown {
  if (path === "/api/v1/config/active") {
    return {
      status: "ok",
      config: {
        nats: {
          subject: "orders.SECRET_SENTINEL_TOKEN",
          raw_subject: "SECRET_SENTINEL_RAW_SUBJECT",
          password: "SECRET_SENTINEL_PASSWORD"
        },
        sink: {
          directory: ".local/SECRET_SENTINEL_PRIVATE_KEY",
          dsn: "SECRET_SENTINEL_DSN"
        },
        payload_preview: "SECRET_SENTINEL_PAYLOAD"
      },
      raw_subjects_visible: false
    };
  }
  return endpointFixtureForPath(path);
}

function endpointFixtureForPath(path: string): unknown {
  if (path === "/api/v1/flows/graph") {
    return {
      schema: "nats_sinks.console.flow_graph.v1",
      status: "ok",
      mode: "runtime-health",
      generated_at: "2026-01-01T00:00:00Z",
      metrics_status: "ok",
      metrics_freshness: {
        status: "fresh",
        snapshot_age_seconds: 3.2
      },
      raw_subjects_visible: false,
      nodes: [
        flowNode("nats", "nats_source", "NATS inflow", "source", "healthy", "inflow", 12.4),
        flowNode("stream", "jetstream_stream", "ORDERS", "JetStream stream", "healthy", "jetstream", 12.4),
        flowNode("consumer", "durable_consumer", "orders-sink-durable", "durable consumer", "healthy", "consumer", 12.4),
        flowNode("runner", "runner", "nats-sinks runner", "commit first / ACK last", "healthy", "runner", 12.4),
        flowNode("envelope", "stage", "NatsEnvelope", "normalization", "healthy", "runner", 12.4),
        flowNode("pre-sink-policy", "policy_gate", "pre-sink policy", "policy gate", "healthy", "policy", 12.4),
        flowNode("route-selector", "route_selector", "route selector", "orders route", "healthy", "routing", 12.4),
        flowNode("fanout", "fanout", "fanout", "2 sinks", "healthy", "routing", 12.4),
        flowNode("sink:oracle_orders", "sink", "oracle_orders", "Oracle DB sink", "healthy", "sinks", 9.4),
        flowNode("destination:oracle_orders", "destination", "ORDERS_EVENTS", "table", "healthy", "destinations", 9.4),
        flowNode("dlq", "dlq", "dead-letter", "DLQ", "warning", "dlq", 0.2, 12),
        flowNode("metrics", "observability", "metrics snapshot", "observability", "healthy", "observability", 12.4)
      ],
      edges: [
        flowEdge("nats-to-stream", "nats", "stream", "traffic", "12.4 msg/s"),
        flowEdge("stream-to-consumer", "stream", "consumer", "traffic", "12.4 msg/s"),
        flowEdge("consumer-to-runner", "consumer", "runner", "traffic", "12.4 msg/s"),
        flowEdge("runner-to-envelope", "runner", "envelope", "traffic", "commit first"),
        flowEdge("envelope-to-policy", "envelope", "pre-sink-policy", "policy", "policy pass"),
        flowEdge("policy-to-route", "pre-sink-policy", "route-selector", "steering", "orders route"),
        flowEdge("route-to-fanout", "route-selector", "fanout", "steering", "2 sinks"),
        flowEdge("fanout-to-oracle", "fanout", "sink:oracle_orders", "steering", "orders route", {
          summary: "fanout to oracle_orders",
          route_name: "orders route",
          sink_name: "oracle_orders",
          redacted_config: {
            subject_family: "orders",
            raw_subject: "SECRET_SENTINEL_RAW_SUBJECT"
          }
        }),
        flowEdge("oracle-to-table", "sink:oracle_orders", "destination:oracle_orders", "traffic", "9.4 msg/s"),
        flowEdge("policy-to-dlq", "pre-sink-policy", "dlq", "dlq", "DLQ 12", {
          summary: "validation failures go to DLQ",
          route_name: "orders route",
          redacted_config: {
            subject: "[SUBJECT_REDACTED]"
          }
        }),
        flowEdge("runner-to-metrics", "runner", "metrics", "observability", "metrics")
      ]
    };
  }
  if (path === "/api/v1/sinks") {
    return {
      status: "ok",
      sinks: [
        {
          name: "oracle-primary",
          type: "oracle",
          durable_success_boundary: "sink commit before ACK",
          idempotency: "deterministic message identity"
        }
      ]
    };
  }
  if (path === "/api/v1/metrics/current") {
    return {
      status: "ok",
      rows: [
        {
          name: "messages_written_total",
          kind: "counter",
          value: 42,
          description: "Messages written"
        }
      ]
    };
  }
  if (path === "/api/v1/alerts") {
    return {
      status: "ok",
      alerts: [
        {
          id: "metric-messages_dlq_total",
          severity: "warning",
          title: "DLQ count is non-zero",
          reason: "safe aggregate metric is above zero"
        }
      ]
    };
  }
  if (path.startsWith("/api/v1/reports/")) {
    return {
      schema: "nats_sinks.console.report.v1",
      report: path.replace("/api/v1/reports/", ""),
      classification: bootstrapFixture()
    };
  }
  return {
    status: "ok",
    path,
    metrics_status: "ok",
    config_status: "ok",
    rows: []
  };
}

function flowNode(
  id: string,
  type: string,
  label: string,
  subtitle: string,
  status: string,
  layer: string,
  rate: number,
  dlq = 0
): unknown {
  return {
    id,
    type,
    label,
    subtitle,
    status,
    layer,
    metrics: {
      total: 1000,
      total_in: 1000,
      total_out: 980,
      rate_out_per_sec: rate,
      rate_per_sec: rate,
      failed: dlq > 0 ? 2 : 0,
      retries: dlq > 0 ? 3 : 0,
      dlq,
      last_seen: "2026-01-01T00:00:00Z"
    },
    badges: [
      {
        label: dlq > 0 ? `DLQ ${dlq}` : `${rate} msg/s`,
        intent: dlq > 0 ? "warning" : "success"
      }
    ],
    redacted_config: {
      subject: "[SUBJECT_REDACTED]"
    }
  };
}

function flowEdge(
  id: string,
  source: string,
  target: string,
  type: string,
  label: string,
  steering?: Record<string, unknown>
): unknown {
  return {
    id,
    source,
    target,
    type,
    label,
    status: type === "dlq" ? "warning" : "healthy",
    animated: type !== "dlq",
    width_hint: type === "traffic" ? 3 : 2,
    metrics: {
      total: 1000,
      rate_per_sec: type === "dlq" ? 0.2 : 12.4,
      failed: type === "dlq" ? 2 : 0,
      retries: type === "dlq" ? 3 : 0,
      dlq: type === "dlq" ? 12 : 0,
      last_seen: "2026-01-01T00:00:00Z"
    },
    steering:
      steering ??
      {
        summary: `${source} to ${target}`,
        route_name: "orders route",
        redacted_config: {
          subject: "[SUBJECT_FAMILY: orders]"
        }
      }
  };
}
