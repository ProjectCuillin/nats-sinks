import {
  Button,
  Card,
  Classes,
  FormGroup,
  H3,
  HTMLSelect,
  InputGroup,
  Navbar,
  Spinner,
  Tag
} from "@blueprintjs/core";
import { IconNames } from "@blueprintjs/icons";
import { useEffect, useMemo, useState } from "react";
import {
  fetchBootstrap,
  fetchEndpoint,
  fetchSession,
  login,
  logout,
  postEndpoint,
  redactForDisplay
} from "./api";
import type {
  BootstrapResponse,
  ClassificationBanner,
  NavItem,
  SessionResponse
} from "./types";

const DEFAULT_BANNER: ClassificationBanner = {
  label: "CLASSIFICATION NOT CONFIGURED",
  short_label: "CNC",
  caveat: null,
  releasability: null,
  environment_name: "LOCAL",
  system_name: "nats-sinks",
  foreground_color: "#ffffff",
  background_color: "#5c0000",
  border_color: "#ff7373",
  warning_text: "Review local console classification configuration"
};

const NAV_ITEMS: NavItem[] = [
  { id: "overview", label: "Overview", endpoint: "/status" },
  { id: "flows", label: "Flows", endpoint: "/flows/graph" },
  { id: "sinks", label: "Sinks", endpoint: "/sinks" },
  { id: "metrics", label: "Metrics", endpoint: "/metrics/current" },
  { id: "active-config", label: "Active Config", endpoint: "/config/active" },
  { id: "alerts", label: "Alerts", endpoint: "/alerts" },
  { id: "dlq", label: "DLQ", endpoint: "/dlq/summary" },
  { id: "observability", label: "Observability Policy", endpoint: "/observability/policy" },
  { id: "security", label: "Security / Classification", endpoint: "/classification" },
  { id: "reports", label: "Reports", endpoint: "/reports/operational-snapshot" },
  { id: "audit", label: "Audit Log", endpoint: "/audit" },
  { id: "admin", label: "Admin", endpoint: "/admin/users" },
  { id: "help", label: "Help" }
];

const REPORTS = [
  { label: "Operational Snapshot", endpoint: "/reports/operational-snapshot" },
  { label: "Redacted Config", endpoint: "/reports/config" },
  { label: "Metrics Summary", endpoint: "/reports/metrics" },
  { label: "Alert History", endpoint: "/reports/alerts" },
  { label: "Sink Inventory", endpoint: "/reports/sinks" },
  { label: "DLQ Summary", endpoint: "/reports/dlq" },
  { label: "Audit Log", endpoint: "/reports/audit" }
];

const AUTO_REFRESH_MS = 5000;

type PageState = {
  loading: boolean;
  error: string | null;
  payload: unknown;
};

export function App(): JSX.Element {
  const [bootstrap, setBootstrap] = useState<BootstrapResponse | null>(null);
  const [session, setSession] = useState<SessionResponse | null>(null);
  const [csrfToken, setCsrfToken] = useState<string | null>(null);
  const [selectedPage, setSelectedPage] = useState("overview");
  const [pageState, setPageState] = useState<PageState>({
    loading: false,
    error: null,
    payload: null
  });

  const banner = bootstrap?.classification.banner ?? DEFAULT_BANNER;
  const currentNav = useMemo(
    () => NAV_ITEMS.find((item) => item.id === selectedPage) ?? NAV_ITEMS[0],
    [selectedPage]
  );

  useEffect(() => {
    let alive = true;
    async function boot(): Promise<void> {
      try {
        const nextBootstrap = await fetchBootstrap();
        const nextSession = await fetchSession();
        if (alive) {
          setBootstrap(nextBootstrap);
          setSession(nextSession);
        }
      } catch {
        if (alive) {
          setBootstrap({
            version: "unknown",
            phase: "unavailable",
            read_only: true,
            delivery_controls_enabled: false,
            classification: { banner: DEFAULT_BANNER }
          });
          setSession({ authenticated: false, locked: false, user: null });
        }
      }
    }
    void boot();
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!session?.authenticated) {
      return;
    }
    void loadPage(currentNav);
    const timer = window.setInterval(() => {
      void loadPage(currentNav, { showLoading: false });
    }, AUTO_REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [currentNav, session?.authenticated]);

  async function loadPage(
    item: NavItem,
    { showLoading = true }: { showLoading?: boolean } = {}
  ): Promise<void> {
    if (!item.endpoint) {
      setPageState({ loading: false, error: null, payload: helpPayload() });
      return;
    }
    if (showLoading) {
      setPageState({ loading: true, error: null, payload: null });
    }
    try {
      const payload = await fetchEndpoint<unknown>(item.endpoint);
      setPageState({ loading: false, error: null, payload: redactForDisplay(payload) });
    } catch (error) {
      const message = error instanceof Error ? error.message : "Unable to load this console page.";
      setPageState({ loading: false, error: message, payload: null });
    }
  }

  async function handleLogin(username: string, password: string): Promise<void> {
    const result = await login(username, password);
    setCsrfToken(result.csrf_token);
    setSession(result.session);
  }

  async function handleLogout(): Promise<void> {
    await logout(csrfToken);
    setCsrfToken(null);
    setSession({ authenticated: false, locked: false, user: null });
  }

  async function handleAlertAction(alertId: string, action: "ack" | "notes"): Promise<void> {
    await postEndpoint(`/alerts/${encodeURIComponent(alertId)}/${action}`, csrfToken, {
      note: "Reviewed locally"
    });
    await loadPage(currentNav);
  }

  return (
    <div className={`${Classes.DARK} console-root`}>
      <ClassificationBanner banner={banner} position="top" />
      {!session?.authenticated ? (
        <LoginScreen banner={banner} onLogin={handleLogin} />
      ) : (
        <AuthenticatedShell
          banner={banner}
          bootstrap={bootstrap}
          csrfToken={csrfToken}
          currentNav={currentNav}
          pageState={pageState}
          selectedPage={selectedPage}
          session={session}
          onAlertAction={handleAlertAction}
          onLoadEndpoint={async (endpoint) => redactForDisplay(await fetchEndpoint(endpoint))}
          onLogout={handleLogout}
          onSelectPage={setSelectedPage}
        />
      )}
      <ClassificationBanner banner={banner} position="bottom" />
    </div>
  );
}

function ClassificationBanner({
  banner,
  position
}: {
  banner: ClassificationBanner;
  position: "top" | "bottom";
}): JSX.Element {
  const caveat = [banner.caveat, banner.releasability, banner.warning_text].filter(Boolean).join(" | ");
  return (
    <div
      className={`classification-banner classification-banner-${position}`}
      style={{
        backgroundColor: banner.background_color,
        borderColor: banner.border_color,
        color: banner.foreground_color
      }}
      data-testid={`classification-${position}`}
    >
      <strong>{banner.label}</strong>
      <span>{banner.environment_name}</span>
      {caveat ? <span>{caveat}</span> : null}
    </div>
  );
}

function LoginScreen({
  banner,
  onLogin
}: {
  banner: ClassificationBanner;
  onLogin: (username: string, password: string) => Promise<void>;
}): JSX.Element {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function submit(event: React.FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await onLogin(username, password);
    } catch {
      setError("Login failed. Check the local console account and try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="login-screen">
      <Card className="login-card" elevation={2}>
        <H3>nats-sinks Local Admin Console</H3>
        <p className="muted">
          {banner.system_name} | {banner.environment_name}
        </p>
        <form onSubmit={submit}>
          <FormGroup label="Username" labelFor="username">
            <InputGroup
              id="username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
            />
          </FormGroup>
          <FormGroup label="Password" labelFor="password">
            <InputGroup
              id="password"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </FormGroup>
          {error ? (
            <p className="error-text" role="alert">
              {error}
            </p>
          ) : null}
          <Button intent="primary" type="submit" loading={submitting} icon={IconNames.LOG_IN}>
            Sign in
          </Button>
        </form>
      </Card>
    </main>
  );
}

function AuthenticatedShell({
  bootstrap,
  csrfToken,
  currentNav,
  pageState,
  selectedPage,
  session,
  onAlertAction,
  onLoadEndpoint,
  onLogout,
  onSelectPage
}: {
  banner: ClassificationBanner;
  bootstrap: BootstrapResponse | null;
  csrfToken: string | null;
  currentNav: NavItem;
  pageState: PageState;
  selectedPage: string;
  session: SessionResponse;
  onAlertAction: (alertId: string, action: "ack" | "notes") => Promise<void>;
  onLoadEndpoint: (endpoint: string) => Promise<unknown>;
  onLogout: () => Promise<void>;
  onSelectPage: (page: string) => void;
}): JSX.Element {
  const status = recordValue(pageState.payload, "metrics_status") ?? "metrics unknown";
  return (
    <div className="app-shell">
      <Navbar className="app-header">
        <Navbar.Group align="left">
          <Navbar.Heading>nats-sinks Console</Navbar.Heading>
          <Navbar.Divider />
          <Tag minimal>{bootstrap?.phase ?? "phase unknown"}</Tag>
          <Tag intent="primary">READ ONLY</Tag>
          <Tag>{String(status)}</Tag>
        </Navbar.Group>
        <Navbar.Group align="right">
          <span className="current-user">
            {session.user?.username ?? "unknown"} / {session.user?.role ?? "unknown"}
          </span>
          <Button minimal icon={IconNames.LOG_OUT} onClick={() => void onLogout()}>
            Logout
          </Button>
        </Navbar.Group>
      </Navbar>
      <aside className="side-nav" aria-label="Console navigation">
        {NAV_ITEMS.map((item) => (
          <Button
            key={item.id}
            alignText="left"
            minimal
            active={selectedPage === item.id}
            onClick={() => onSelectPage(item.id)}
          >
            {item.label}
          </Button>
        ))}
      </aside>
      <main className="content-panel">
        <section className="page-title-row">
          <div>
            <p className="eyebrow">Phase 1</p>
            <h1>{currentNav.label}</h1>
          </div>
          <HTMLSelect
            aria-label="View mode"
            value="runtime"
            options={[{ label: "Runtime Health", value: "runtime" }]}
          />
        </section>
        <PageBody
          csrfToken={csrfToken}
          currentNav={currentNav}
          pageState={pageState}
          session={session}
          onAlertAction={onAlertAction}
          onLoadEndpoint={onLoadEndpoint}
        />
      </main>
      <Inspector payload={pageState.payload} />
    </div>
  );
}

function PageBody({
  currentNav,
  pageState,
  session,
  onAlertAction,
  onLoadEndpoint
}: {
  csrfToken: string | null;
  currentNav: NavItem;
  pageState: PageState;
  session: SessionResponse;
  onAlertAction: (alertId: string, action: "ack" | "notes") => Promise<void>;
  onLoadEndpoint: (endpoint: string) => Promise<unknown>;
}): JSX.Element {
  if (pageState.loading) {
    return (
      <Card className="state-card">
        <Spinner size={28} />
        <span>Loading local console data</span>
      </Card>
    );
  }
  if (pageState.error) {
    return (
      <Card className="state-card error-state" role="alert">
        {pageState.error}
      </Card>
    );
  }
  const payload = asRecord(pageState.payload);
  switch (currentNav.id) {
    case "overview":
      return <OverviewPage payload={payload} />;
    case "flows":
      return <FlowsPage payload={payload} />;
    case "sinks":
      return <SinksPage payload={payload} />;
    case "metrics":
      return <MetricsPage payload={payload} />;
    case "active-config":
      return <ActiveConfigPage payload={payload} />;
    case "alerts":
      return <AlertsPage payload={payload} session={session} onAlertAction={onAlertAction} />;
    case "dlq":
      return <DlqPage payload={payload} />;
    case "observability":
      return <ObservabilityPage payload={payload} />;
    case "security":
      return <SecurityPage payload={payload} />;
    case "reports":
      return <ReportsPage payload={payload} onLoadEndpoint={onLoadEndpoint} />;
    case "audit":
      return <TablePage rows={arrayValue(payload, "entries")} emptyLabel="No audit entries" />;
    case "admin":
      return session.user?.role === "security_admin" ? (
        <TablePage rows={arrayValue(payload, "users")} emptyLabel="No local users" />
      ) : (
        <Card className="state-card">Security/Admin role required.</Card>
      );
    case "help":
      return <HelpPage />;
    default:
      return <JsonCard payload={payload} />;
  }
}

function OverviewPage({ payload }: { payload: Record<string, unknown> }): JSX.Element {
  return (
    <div className="dashboard-grid">
      <MetricCard label="Console" value="HEALTHY" tone="good" />
      <MetricCard label="Config" value={String(payload.config_status ?? "unknown").toUpperCase()} />
      <MetricCard label="Metrics" value={String(payload.metrics_status ?? "unknown").toUpperCase()} />
      <MetricCard label="Delivery Controls" value="DISABLED" tone="neutral" />
      <MetricCard label="Read Only" value={String(payload.read_only ?? true).toUpperCase()} />
      <MetricCard label="Metrics Age" value={formatValue(payload.metrics_age_seconds)} />
    </div>
  );
}

function FlowsPage({ payload }: { payload: Record<string, unknown> }): JSX.Element {
  const [mode, setMode] = useState("Logical Flow");
  const [zoom, setZoom] = useState(1);
  const [selectedNode, setSelectedNode] = useState<Record<string, unknown> | null>(null);
  const nodes = arrayValue(payload, "nodes");
  const edges = arrayValue(payload, "edges");
  return (
    <div className="flow-layout">
      <div className="flow-toolbar">
        <HTMLSelect
          aria-label="Graph mode"
          value={mode}
          onChange={(event) => setMode(event.currentTarget.value)}
          options={[
            "Logical Flow",
            "Runtime Health",
            "Failure / DLQ Path",
            "Security / Custody Path",
            "Fanout / Routing View",
            "Observability View"
          ]}
        />
        <Button icon={IconNames.ZOOM_IN} onClick={() => setZoom((value) => value + 0.1)}>
          Zoom
        </Button>
        <Button icon={IconNames.ZOOM_OUT} onClick={() => setZoom((value) => Math.max(0.5, value - 0.1))}>
          Shrink
        </Button>
        <Button icon={IconNames.FULLSCREEN} onClick={() => setZoom(1)}>
          Fit
        </Button>
        <Button icon={IconNames.RESET} onClick={() => setSelectedNode(null)}>
          Reset
        </Button>
        <Tag>{mode}</Tag>
      </div>
      <div className="flow-canvas" style={{ transform: `scale(${zoom})`, transformOrigin: "top left" }}>
        {nodes.map((node, index) => {
          const rendered = asRecord(node);
          return (
            <button
              key={String(rendered.id ?? index)}
              className="flow-node"
              onClick={() => setSelectedNode(rendered)}
              type="button"
            >
              <strong>{String(rendered.label ?? rendered.id ?? "node")}</strong>
              <span>{String(rendered.kind ?? "stage")}</span>
              <Tag minimal>{String(rendered.status ?? "UNKNOWN").toUpperCase()}</Tag>
            </button>
          );
        })}
      </div>
      <Card className="data-card">
        <h2>Edges</h2>
        <ul className="compact-list">
          {edges.map((edge, index) => {
            const rendered = asRecord(edge);
            return (
              <li key={`${String(rendered.source)}-${String(rendered.target)}-${index}`}>
                {String(rendered.source)} to {String(rendered.target)}
              </li>
            );
          })}
        </ul>
      </Card>
      <Card className="data-card">
        <h2>Selected Node</h2>
        <pre>{JSON.stringify(selectedNode ?? { state: "No node selected" }, null, 2)}</pre>
      </Card>
    </div>
  );
}

function SinksPage({ payload }: { payload: Record<string, unknown> }): JSX.Element {
  const sinks = arrayValue(payload, "sinks");
  return (
    <div className="card-list">
      {sinks.map((sink, index) => {
        const rendered = asRecord(sink);
        return (
          <Card className="data-card" key={String(rendered.name ?? index)}>
            <h2>{String(rendered.name ?? "sink")}</h2>
            <p>{String(rendered.type ?? "unknown")}</p>
            <Tag>{String(rendered.durable_success_boundary ?? "commit before ACK")}</Tag>
            <p className="muted">{String(rendered.idempotency ?? "idempotency not configured")}</p>
          </Card>
        );
      })}
    </div>
  );
}

function MetricsPage({ payload }: { payload: Record<string, unknown> }): JSX.Element {
  return <TablePage rows={arrayValue(payload, "rows")} emptyLabel="No metrics rows" />;
}

function ActiveConfigPage({ payload }: { payload: Record<string, unknown> }): JSX.Element {
  return (
    <div className="split-grid">
      <Card className="data-card">
        <h2>Structured View</h2>
        <p>Status: {String(payload.status ?? "unknown")}</p>
        <p>Raw subjects visible: {String(payload.raw_subjects_visible ?? false)}</p>
        <p>Source: {String(payload.source_path_name ?? "unavailable")}</p>
      </Card>
      <JsonCard payload={payload.config ?? payload} />
    </div>
  );
}

function AlertsPage({
  payload,
  session,
  onAlertAction
}: {
  payload: Record<string, unknown>;
  session: SessionResponse;
  onAlertAction: (alertId: string, action: "ack" | "notes") => Promise<void>;
}): JSX.Element {
  const alerts = arrayValue(payload, "alerts");
  const canWrite = ["operator", "security_admin"].includes(session.user?.role ?? "");
  if (!alerts.length) {
    return <Card className="state-card">No local alerts</Card>;
  }
  return (
    <div className="card-list">
      {alerts.map((alert, index) => {
        const rendered = asRecord(alert);
        const alertId = String(rendered.id ?? `alert-${index}`);
        return (
          <Card className="data-card" key={alertId}>
            <h2>{String(rendered.title ?? alertId)}</h2>
            <Tag intent={String(rendered.severity) === "warning" ? "warning" : "none"}>
              {String(rendered.severity ?? "info").toUpperCase()}
            </Tag>
            <p>{String(rendered.reason ?? "No reason supplied")}</p>
            <Button
              disabled={!canWrite}
              icon={IconNames.TICK}
              onClick={() => void onAlertAction(alertId, "ack")}
            >
              Acknowledge locally
            </Button>
            <Button
              disabled={!canWrite}
              icon={IconNames.COMMENT}
              onClick={() => void onAlertAction(alertId, "notes")}
            >
              Add local note
            </Button>
          </Card>
        );
      })}
    </div>
  );
}

function DlqPage({ payload }: { payload: Record<string, unknown> }): JSX.Element {
  return (
    <div className="dashboard-grid">
      <MetricCard label="DLQ Total" value={formatValue(payload.messages_dlq_total)} />
      <MetricCard label="DLQ Publish Errors" value={formatValue(payload.dlq_publish_errors_total)} />
      <MetricCard label="Payloads Visible" value={String(payload.payloads_visible ?? false).toUpperCase()} />
      <MetricCard label="Replay Supported" value={String(payload.replay_supported ?? false).toUpperCase()} />
    </div>
  );
}

function ObservabilityPage({ payload }: { payload: Record<string, unknown> }): JSX.Element {
  return (
    <div className="split-grid">
      <MetricCard
        label="External Export"
        value={String(payload.external_export_enabled ?? false).toUpperCase()}
      />
      <MetricCard
        label="Raw Subjects Visible"
        value={String(payload.raw_subjects_visible ?? false).toUpperCase()}
      />
      <MetricCard
        label="Subject Aware Metrics"
        value={String(payload.subject_aware_metrics_enabled ?? false).toUpperCase()}
      />
      <TablePage rows={arrayValue(payload, "warnings").map((warning) => ({ warning }))} emptyLabel="No warnings" />
    </div>
  );
}

function SecurityPage({ payload }: { payload: Record<string, unknown> }): JSX.Element {
  return <JsonCard payload={payload.banner ?? payload} />;
}

function ReportsPage({
  payload,
  onLoadEndpoint
}: {
  payload: Record<string, unknown>;
  onLoadEndpoint: (endpoint: string) => Promise<unknown>;
}): JSX.Element {
  const [reportPayload, setReportPayload] = useState<unknown>(payload);
  async function loadReport(endpoint: string): Promise<void> {
    setReportPayload(redactForDisplay(await onLoadEndpoint(endpoint)));
  }
  return (
    <div className="split-grid">
      <Card className="data-card">
        <h2>Reports</h2>
        <div className="report-actions">
          {REPORTS.map((report) => (
            <Button key={report.endpoint} onClick={() => void loadReport(report.endpoint)}>
              {report.label}
            </Button>
          ))}
        </div>
      </Card>
      <JsonCard payload={reportPayload} />
    </div>
  );
}

function HelpPage(): JSX.Element {
  return (
    <div className="card-list">
      <Card className="data-card">
        <h2>Delivery Model</h2>
        <p>At-least-once delivery. Commit first. ACK last. Design for redelivery.</p>
      </Card>
      <Card className="data-card">
        <h2>Phase-1 Guardrails</h2>
        <p>Metrics are observational only. DLQ review is summary-only. Payloads and secrets stay hidden.</p>
      </Card>
    </div>
  );
}

function TablePage({ rows, emptyLabel }: { rows: unknown[]; emptyLabel: string }): JSX.Element {
  if (!rows.length) {
    return <Card className="state-card">{emptyLabel}</Card>;
  }
  const headers = Object.keys(asRecord(rows[0]));
  return (
    <Card className="data-card table-card">
      <table>
        <thead>
          <tr>
            {headers.map((header) => (
              <th key={header}>{header}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => {
            const rendered = asRecord(row);
            return (
              <tr key={index}>
                {headers.map((header) => (
                  <td key={header}>{formatValue(rendered[header])}</td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </Card>
  );
}

function MetricCard({
  label,
  value,
  tone = "neutral"
}: {
  label: string;
  value: string;
  tone?: "good" | "neutral";
}): JSX.Element {
  return (
    <Card className={`metric-card metric-card-${tone}`}>
      <span>{label}</span>
      <strong>{value}</strong>
    </Card>
  );
}

function JsonCard({ payload }: { payload: unknown }): JSX.Element {
  return (
    <Card className="data-card">
      <pre>{JSON.stringify(payload ?? { state: "Unavailable" }, null, 2)}</pre>
    </Card>
  );
}

function Inspector({ payload }: { payload: unknown }): JSX.Element {
  const status = recordValue(payload, "status") ?? "unknown";
  return (
    <aside className="inspector-drawer">
      <h2>Inspector</h2>
      <p>Status: {String(status).toUpperCase()}</p>
      <p className="muted">Select graph nodes and report sections for more detail.</p>
    </aside>
  );
}

function asRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function arrayValue(record: Record<string, unknown>, key: string): unknown[] {
  return Array.isArray(record[key]) ? record[key] : [];
}

function recordValue(value: unknown, key: string): unknown {
  return asRecord(value)[key];
}

function formatValue(value: unknown): string {
  if (typeof value === "number") {
    return Number.isInteger(value) ? String(value) : value.toFixed(2);
  }
  if (typeof value === "boolean") {
    return String(value).toUpperCase();
  }
  if (value === null || value === undefined) {
    return "Unavailable";
  }
  if (typeof value === "object") {
    return JSON.stringify(value);
  }
  return String(value);
}

function helpPayload(): Record<string, string[]> {
  return {
    "Delivery model": [
      "At-least-once delivery.",
      "Commit first. ACK last.",
      "Metrics are observational only."
    ],
    "Phase 1": ["No replay controls.", "No raw payload viewer.", "No destination mutation."]
  };
}
