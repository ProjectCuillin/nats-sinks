# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Optional local admin console support.

The console package is intentionally isolated from the delivery runtime. Importing
this package must not start a server, read local files, or affect JetStream ACK
behavior. Runtime-facing code should continue to use the existing CLI and core
modules; the console reads local status artifacts only when its dedicated CLI is
started by an operator.
"""

from nats_sinks.console.auth import (
    ROLE_OPERATOR,
    ROLE_SECURITY_ADMIN,
    ROLE_VIEWER,
    SESSION_COOKIE_NAME,
    ConsoleAuthError,
    ConsoleAuthStore,
    ConsoleSession,
    ConsoleUser,
)
from nats_sinks.console.config import (
    CLASSIFICATION_NOT_CONFIGURED_LABEL,
    CONSOLE_CONFIG_SCHEMA,
    ClassificationBannerConfig,
    ConsoleConfig,
    classification_banner_or_default,
    load_console_config,
)

__all__ = [
    "CLASSIFICATION_NOT_CONFIGURED_LABEL",
    "CONSOLE_CONFIG_SCHEMA",
    "ROLE_OPERATOR",
    "ROLE_SECURITY_ADMIN",
    "ROLE_VIEWER",
    "SESSION_COOKIE_NAME",
    "ClassificationBannerConfig",
    "ConsoleAuthError",
    "ConsoleAuthStore",
    "ConsoleConfig",
    "ConsoleSession",
    "ConsoleUser",
    "classification_banner_or_default",
    "load_console_config",
]
