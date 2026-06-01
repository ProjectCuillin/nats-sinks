import { expect, test, type Page } from "@playwright/test";

const SENTINELS = [
  "SECRET_SENTINEL_PASSWORD",
  "SECRET_SENTINEL_TOKEN",
  "SECRET_SENTINEL_PRIVATE_KEY",
  "SECRET_SENTINEL_PAYLOAD",
  "SECRET_SENTINEL_DSN"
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
  await expect(page.getByRole("button", { name: "Zoom" })).toBeVisible();
  await expect(page.getByRole("button", { name: "JetStreamSinkRunner" })).toBeVisible();

  await page.getByRole("button", { name: "Sinks" }).click();
  await expect(page.getByText("oracle-primary")).toBeVisible();

  await page.getByRole("button", { name: "Metrics" }).click();
  await expect(page.getByRole("columnheader", { name: "name" })).toBeVisible();

  await page.getByRole("button", { name: "Alerts" }).click();
  await page.getByRole("button", { name: "Acknowledge locally" }).click();
  await page.getByRole("button", { name: "Add local note" }).click();

  await page.getByRole("button", { name: "Reports" }).click();
  await page.getByRole("button", { name: "Metrics Summary" }).click();
  await expect(page.locator("pre")).toContainText("metrics");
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
      status: "ok",
      nodes: [
        { id: "nats", label: "NATS connection", kind: "source", status: "healthy" },
        { id: "runner", label: "JetStreamSinkRunner", kind: "runner", status: "healthy" },
        { id: "oracle", label: "oracle-primary", kind: "sink:oracle", status: "healthy" }
      ],
      edges: [
        { source: "nats", target: "runner" },
        { source: "runner", target: "oracle" }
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
