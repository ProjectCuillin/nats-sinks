export type ClassificationBanner = {
  label: string;
  short_label: string;
  caveat: string | null;
  releasability: string | null;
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
