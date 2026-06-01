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
  return {
    status: "ok",
    path,
    metrics_status: "ok",
    config_status: "ok",
    rows: []
  };
}
