import { Button, Card, Classes, FormGroup, H3, HTMLSelect, InputGroup, Navbar, Spinner, Tag } from "@blueprintjs/core";
import { IconNames } from "@blueprintjs/icons";
import { useEffect, useMemo, useState } from "react";
import { fetchBootstrap, fetchEndpoint, fetchSession, login, logout, redactForDisplay } from "./api";
import type { BootstrapResponse, ClassificationBanner, NavItem, SessionResponse, StatusPayload } from "./types";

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
  }, [currentNav, session?.authenticated]);

  async function loadPage(item: NavItem): Promise<void> {
    if (!item.endpoint) {
      setPageState({ loading: false, error: null, payload: helpPayload() });
      return;
    }
    setPageState({ loading: true, error: null, payload: null });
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

  return (
    <div className={`${Classes.DARK} console-root`}>
      <ClassificationBanner banner={banner} position="top" />
      {!session?.authenticated ? (
        <LoginScreen banner={banner} onLogin={handleLogin} />
      ) : (
        <AuthenticatedShell
          banner={banner}
          bootstrap={bootstrap}
          currentNav={currentNav}
          pageState={pageState}
          selectedPage={selectedPage}
          session={session}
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
        <p className="muted">{banner.system_name} | {banner.environment_name}</p>
        <form onSubmit={submit}>
          <FormGroup label="Username" labelFor="username">
            <InputGroup id="username" value={username} onChange={(event) => setUsername(event.target.value)} />
          </FormGroup>
          <FormGroup label="Password" labelFor="password">
            <InputGroup
              id="password"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </FormGroup>
          {error ? <p className="error-text" role="alert">{error}</p> : null}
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
  currentNav,
  pageState,
  selectedPage,
  session,
  onLogout,
  onSelectPage
}: {
  banner: ClassificationBanner;
  bootstrap: BootstrapResponse | null;
  currentNav: NavItem;
  pageState: PageState;
  selectedPage: string;
  session: SessionResponse;
  onLogout: () => Promise<void>;
  onSelectPage: (page: string) => void;
}): JSX.Element {
  const statusPayload = pageState.payload as StatusPayload | null;
  return (
    <div className="app-shell">
      <Navbar className="app-header">
        <Navbar.Group align="left">
          <Navbar.Heading>nats-sinks Console</Navbar.Heading>
          <Navbar.Divider />
          <Tag minimal>{bootstrap?.phase ?? "phase unknown"}</Tag>
          <Tag intent="primary">READ ONLY</Tag>
          <Tag>{statusPayload?.metrics_status ?? "metrics unknown"}</Tag>
        </Navbar.Group>
        <Navbar.Group align="right">
          <span className="current-user">{session.user?.username ?? "unknown"} / {session.user?.role ?? "unknown"}</span>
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
        <PageBody pageState={pageState} />
      </main>
      <aside className="inspector-drawer">
        <h2>Inspector</h2>
        <p className="muted">Select graph nodes and table rows for details in the next implementation slice.</p>
      </aside>
    </div>
  );
}

function PageBody({ pageState }: { pageState: PageState }): JSX.Element {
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
  return (
    <Card className="data-card">
      <pre>{JSON.stringify(pageState.payload ?? { state: "Unavailable" }, null, 2)}</pre>
    </Card>
  );
}

function helpPayload(): Record<string, string[]> {
  return {
    "Delivery model": [
      "At-least-once delivery.",
      "Commit first. ACK last.",
      "Metrics are observational only."
    ],
    "Phase 1": [
      "No replay controls.",
      "No raw payload viewer.",
      "No destination mutation."
    ]
  };
}
