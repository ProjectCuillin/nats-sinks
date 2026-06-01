#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0
"""Validate the systemd installer in fresh Debian and Oracle Linux 9 containers.

The helper is local and opt-in because it pulls base images, installs operating
system packages, and runs package installation inside short-lived containers.
It uses a fake `systemctl` because ordinary Docker containers do not boot
systemd. The validation still proves the installer can detect the distro,
install Python dependencies, install nats-sinks, install service assets, create
the console admin through the optional console extra, and leave systemd actions
recorded for review.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEBIAN_IMAGE = "debian:bookworm-slim"
DEFAULT_ORACLE_IMAGE = "container-registry.oracle.com/os/oraclelinux:9-slim"
DEFAULT_TIMEOUT_SECONDS = 900
MIN_TIMEOUT_SECONDS = 120
MAX_TIMEOUT_SECONDS = 1800


class SystemdInstallContainerError(RuntimeError):
    """Raised when systemd installer container validation fails."""


@dataclass(frozen=True)
class DistroTarget:
    """One distro validation target."""

    name: str
    image: str


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse bounded local validation arguments."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--distro",
        choices=("all", "debian", "oracle-linux"),
        default="all",
        help="Distribution validation target.",
    )
    parser.add_argument(
        "--debian-image",
        default=DEFAULT_DEBIAN_IMAGE,
        help="Debian-family container image to use.",
    )
    parser.add_argument(
        "--oracle-linux-image",
        default=DEFAULT_ORACLE_IMAGE,
        help="Oracle Linux 9 container image to use.",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="Maximum seconds per container validation run.",
    )
    return parser.parse_args(argv)


def validate_args(args: argparse.Namespace) -> None:
    """Reject unsafe or unbounded local validation arguments."""

    timeout = int(args.timeout_seconds)
    if timeout < MIN_TIMEOUT_SECONDS or timeout > MAX_TIMEOUT_SECONDS:
        raise SystemdInstallContainerError(
            f"--timeout-seconds must be between {MIN_TIMEOUT_SECONDS} and {MAX_TIMEOUT_SECONDS}."
        )
    if not shutil.which("docker"):
        raise SystemdInstallContainerError("docker is required for container installer validation.")


def targets_from_args(args: argparse.Namespace) -> tuple[DistroTarget, ...]:
    """Return the requested distro validation targets."""

    targets = {
        "debian": DistroTarget("debian", str(args.debian_image)),
        "oracle-linux": DistroTarget("oracle-linux", str(args.oracle_linux_image)),
    }
    if args.distro == "all":
        return (targets["debian"], targets["oracle-linux"])
    return (targets[str(args.distro)],)


def docker_command(target: DistroTarget) -> list[str]:
    """Build the fixed Docker command for one installer validation run."""

    return [
        "docker",
        "run",
        "--rm",
        "--name",
        f"nats-sinks-systemd-install-{target.name}",
        "--mount",
        f"type=bind,src={REPO_ROOT},dst=/workspace,readonly",
        "--env",
        "NATS_SINKS_INSTALL_REF=container-local",
        "--env",
        "NATS_SINKS_PACKAGE_SPEC=/workspace[console]",
        "--env",
        "NATS_SINKS_CONSOLE_INITIAL_PASSWORD=nats-sinks-console-validation-only",
        target.image,
        "sh",
        "-eu",
        "-c",
        _container_validation_script(),
    ]


def _container_validation_script() -> str:
    """Return the fixed shell script executed inside the validation container."""

    return r"""
cat >/usr/local/bin/systemctl <<'EOS'
#!/usr/bin/env sh
printf '%s\n' "$*" >> /tmp/systemctl.calls
exit 0
EOS
chmod +x /usr/local/bin/systemctl

sh /workspace/scripts/install-systemd.sh

test -x /opt/nats-sinks/venv/bin/nats-sink
test -x /opt/nats-sinks/venv/bin/nats-sink-console
/opt/nats-sinks/venv/bin/nats-sink --version >/tmp/nats-sink.version
/opt/nats-sinks/venv/bin/nats-sink-console --version >/tmp/nats-sink-console.version

test -f /etc/nats-sinks/config.json
test -f /etc/nats-sinks/nats-sink.env
test -f /etc/nats-sinks/observability.prometheus.json
test -f /etc/nats-sinks/console.json
test -f /etc/systemd/system/nats-sink.service
test -f /etc/systemd/system/nats-sink-console.service
test -f /etc/systemd/system/nats-sink-prometheus-textfile.service
test -f /etc/systemd/system/nats-sink-prometheus-textfile.timer
test -f /etc/systemd/system/nats-sink-prometheus-http.service
test -f /etc/systemd/system/nats-sink-otlp.service
test -f /etc/systemd/system/nats-sink-otlp.timer
test -f /etc/systemd/system/nats-sink-nats-monitoring.service
test -f /etc/systemd/system/nats-sink-nats-monitoring.timer

grep -q '127.0.0.1' /etc/nats-sinks/console.json
grep -q 'nats-sink-console serve --config /etc/nats-sinks/console.json' \
  /etc/systemd/system/nats-sink-console.service
grep -q 'enable nats-sink' /tmp/systemctl.calls

/opt/nats-sinks/venv/bin/nats-sink-console user create-admin \
  --config /etc/nats-sinks/console.json \
  --username admin \
  --password-env NATS_SINKS_CONSOLE_INITIAL_PASSWORD >/tmp/console-admin.out
grep -q 'Created local console Security/Admin user: admin' /tmp/console-admin.out
test -f /var/lib/nats-sink/console.db
"""


def run_target(target: DistroTarget, *, timeout_seconds: int) -> None:
    """Run one distro validation container and fail closed on errors."""

    sys.stdout.write(f"Running systemd installer validation for {target.name}...\n")
    completed = subprocess.run(  # noqa: S603 - fixed Docker argv; no shell interpolation.
        docker_command(target),
        cwd=REPO_ROOT,
        check=False,
        text=True,
        timeout=timeout_seconds,
    )
    if completed.returncode != 0:
        raise SystemdInstallContainerError(
            f"{target.name} installer validation failed with exit code {completed.returncode}."
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the requested installer validation containers."""

    args = parse_args(argv)
    try:
        validate_args(args)
        for target in targets_from_args(args):
            run_target(target, timeout_seconds=int(args.timeout_seconds))
        sys.stdout.write("Systemd installer container validation passed.\n")
        return 0
    except (SystemdInstallContainerError, subprocess.SubprocessError) as exc:
        sys.stderr.write(f"Systemd installer container validation failed: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
