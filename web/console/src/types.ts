export type ClassificationBanner = {
  schema?: string;
  generated_at?: string;
  jurisdiction?: string | null;
  framework?: string | null;
  country_code?: string | null;
  country_name?: string | null;
  generic_level?: string;
  local_label?: string;
  local_abbr?: string | null;
  english_label?: string | null;
  display_text?: string;
  short_text?: string | null;
  nominal_data?: boolean;
  nominal_data_label?: string | null;
  tlp?: string | null;
  handling?: string[];
  caveats?: string[];
  dissemination_controls?: string[];
  placements?: string[];
  screen_reader_text?: string;
  max_classification_mode?: string;
  source?: string;
  warning?: string | null;
  label: string;
  short_label: string | null;
  caveat: string | null;
  releasability: string | string[] | null;
  environment_name: string;
  system_name: string;
  foreground_color: string;
  background_color: string;
  border_color: string;
  warning_text: string | null;
};

export type BootstrapResponse = {
  version: string;
  phase: string;
  read_only: boolean;
  delivery_controls_enabled: boolean;
  classification: {
    banner: ClassificationBanner;
  };
};

export type SessionUser = {
  username: string;
  role: string;
};

export type SessionResponse = {
  authenticated: boolean;
  locked: boolean;
  user: SessionUser | null;
};

export type ApiError = {
  error: string;
  message: string;
};

export type LoginResponse = {
  csrf_token: string;
  session: SessionResponse;
};

export type StatusPayload = {
  metrics_status?: string;
  config_status?: string;
};

export type NavItem = {
  id: string;
  label: string;
  endpoint?: string;
};

export type FlowStatus = "healthy" | "warning" | "failing" | "stale" | "disabled" | "unknown";

export type FlowMetricSummary = {
  total_in?: number | null;
  total_out?: number | null;
  total?: number | null;
  rate_in_per_sec?: number | null;
  rate_out_per_sec?: number | null;
  rate_per_sec?: number | null;
  failed?: number | null;
  retries?: number | null;
  dlq?: number | null;
  latency_ms_p50?: number | null;
  latency_ms_p95?: number | null;
  last_seen?: string | null;
};

export type FlowBadge = {
  label: string;
  intent?: "none" | "primary" | "success" | "warning" | "danger";
};

export type FlowAlertSummary = {
  id: string;
  severity: FlowStatus | "info";
  title: string;
  reason: string;
  source_type?: "node" | "edge";
  source_id?: string;
  first_seen?: string | null;
  last_seen?: string | null;
  metric?: string | null;
  safe_next_step?: string | null;
};

export type FlowNodePayload = {
  id: string;
  type?: string;
  kind?: string;
  label: string;
  subtitle?: string;
  status: FlowStatus | string;
  layer?: string;
  icon?: string;
  metrics?: FlowMetricSummary;
  badges?: FlowBadge[];
  redacted_config?: Record<string, unknown>;
  details?: Record<string, unknown>;
  alerts?: FlowAlertSummary[];
  warnings?: FlowAlertSummary[];
};

export type FlowEdgeSteering = {
  summary?: string;
  route_name?: string | null;
  fanout_branch?: string | null;
  sink_name?: string | null;
  policy?: string | null;
  redacted_config?: Record<string, unknown>;
};

export type FlowEdgePayload = {
  id?: string;
  source: string;
  target: string;
  type?: string;
  label?: string;
  status?: FlowStatus | string;
  animated?: boolean;
  width_hint?: number;
  metrics?: FlowMetricSummary;
  steering?: FlowEdgeSteering;
  alerts?: FlowAlertSummary[];
  warnings?: FlowAlertSummary[];
};

export type FlowGraphPayload = {
  schema?: string;
  generated_at?: string | null;
  mode?: string;
  status?: string;
  metrics_status?: string;
  raw_subjects_visible?: boolean;
  config_fingerprint?: string | null;
  nodes?: FlowNodePayload[];
  edges?: FlowEdgePayload[];
  legend?: Array<{ status: string; label: string }>;
  groups?: Array<{ id: string; label: string; collapsed?: boolean; node_ids?: string[] }>;
};

export type FlowInspectorPayload =
  | {
      inspector_type: "flow-node";
      node: FlowNodePayload;
      upstream: FlowEdgePayload[];
      downstream: FlowEdgePayload[];
    }
  | {
      inspector_type: "flow-edge";
      edge: FlowEdgePayload;
      source?: FlowNodePayload;
      target?: FlowNodePayload;
    }
  | {
      inspector_type: "flow-summary";
      graph: FlowGraphPayload;
      mode: string;
    }
  | {
      inspector_type: "flow-missing-selection";
      selected: {
        kind: "node" | "edge";
        id: string;
      };
      graph: FlowGraphPayload;
      mode: string;
    };
