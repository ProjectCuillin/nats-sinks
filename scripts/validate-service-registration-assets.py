#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
"""Validate public-safe service registration example assets.

The validator is intentionally local-only.  It checks the tracked Consul-style
JSON examples for bounded metadata and secret-looking fields without contacting
Consul or any other registry.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

DEFAULT_EXAMPLE_DIR = Path("examples/service-registration")
MAX_TEXT_LENGTH = 160
MAX_TAGS = 12
MAX_META_FIELDS = 12
MAX_CHECKS = 6
SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:/ -]{1,160}$")
SECRET_KEY_RE = re.compile(
    r"(?i)(?:password|passwd|pwd|token|secret|private[_ -]?key|api[_ -]?key|credential|wallet)"
)
PRIVATE_LOCATOR_RE = re.compile(
    r"(?i)(?:https?://|ssh://|ftp://|www\.|"
    r"\b(?:10|127|169\.254|172\.(?:1[6-9]|2\d|3[0-1])|192\.168)\.\d+\.\d+\.\d+\b|"
    r"\b[A-Za-z0-9.-]+\.(?:internal|corp|local)\b)"
)
ALLOWED_META_KEYS = {
    "component",
    "configuration_profile",
    "deployment_model",
    "durable_success_boundary",
    "observability_profile",
    "runtime",
    "service_role",
    "sink_profile",
}
ALLOWED_CHECK_KEYS = {"id", "name", "args", "interval", "timeout", "notes"}


class ValidationError(ValueError):
    """Raised when an example service registration asset is unsafe or invalid."""


def _reject_duplicate_json_object_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_nonstandard_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant is not allowed: {value}")


def load_json(path: Path) -> dict[str, Any]:
    """Load one strict JSON object from a service-registration example."""

    try:
        raw = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_reject_duplicate_json_object_keys,
            parse_constant=_reject_nonstandard_json_constant,
        )
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValidationError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValidationError(f"{path}: top-level JSON value must be an object")
    return raw


def _assert_safe_text(value: str, *, path: Path, field: str) -> None:
    if not value or len(value) > MAX_TEXT_LENGTH:
        raise ValidationError(f"{path}: {field} must be 1-{MAX_TEXT_LENGTH} characters")
    if not SAFE_TOKEN_RE.fullmatch(value):
        raise ValidationError(f"{path}: {field} contains unsupported characters")
    if SECRET_KEY_RE.search(field) or SECRET_KEY_RE.search(value):
        raise ValidationError(f"{path}: {field} looks like secret-bearing metadata")
    if PRIVATE_LOCATOR_RE.search(value):
        raise ValidationError(f"{path}: {field} contains a private or live locator")


def _walk_strings(value: object) -> Iterable[str]:
    if isinstance(value, str):
        yield value
        return
    if isinstance(value, dict):
        for key, child in value.items():
            yield str(key)
            yield from _walk_strings(child)
        return
    if isinstance(value, list):
        for child in value:
            yield from _walk_strings(child)


def _validate_text_tree(path: Path, value: object) -> None:
    for text in _walk_strings(value):
        if SECRET_KEY_RE.search(text):
            raise ValidationError(f"{path}: example contains secret-looking text: {text!r}")
        if PRIVATE_LOCATOR_RE.search(text):
            raise ValidationError(f"{path}: example contains private locator text: {text!r}")


def _validate_tags(path: Path, tags: object) -> None:
    if not isinstance(tags, list) or len(tags) > MAX_TAGS:
        raise ValidationError(f"{path}: service.tags must be a list with at most {MAX_TAGS} items")
    for index, tag in enumerate(tags):
        if not isinstance(tag, str):
            raise ValidationError(f"{path}: service.tags[{index}] must be a string")
        _assert_safe_text(tag, path=path, field=f"service.tags[{index}]")


def _validate_meta(path: Path, meta: object) -> None:
    if not isinstance(meta, dict) or len(meta) > MAX_META_FIELDS:
        raise ValidationError(
            f"{path}: service.meta must be an object with at most {MAX_META_FIELDS} fields"
        )
    for key, value in meta.items():
        if key not in ALLOWED_META_KEYS:
            raise ValidationError(f"{path}: service.meta.{key} is not an allowed metadata key")
        if not isinstance(value, str):
            raise ValidationError(f"{path}: service.meta.{key} must be a string")
        _assert_safe_text(value, path=path, field=f"service.meta.{key}")


def _validate_check(path: Path, check: object, index: int) -> None:
    if not isinstance(check, dict):
        raise ValidationError(f"{path}: service.checks[{index}] must be an object")
    extra = set(check) - ALLOWED_CHECK_KEYS
    if extra:
        joined = ", ".join(sorted(extra))
        raise ValidationError(f"{path}: service.checks[{index}] has unsupported keys: {joined}")
    args = check.get("args")
    if not isinstance(args, list) or not args:
        raise ValidationError(f"{path}: service.checks[{index}].args must be a non-empty list")
    for field in ("id", "name", "interval", "timeout"):
        value = check.get(field)
        if not isinstance(value, str):
            raise ValidationError(f"{path}: service.checks[{index}].{field} must be a string")
        _assert_safe_text(value, path=path, field=f"service.checks[{index}].{field}")
    for arg_index, arg in enumerate(args):
        if not isinstance(arg, str):
            raise ValidationError(
                f"{path}: service.checks[{index}].args[{arg_index}] must be a string"
            )
        _assert_safe_text(
            arg,
            path=path,
            field=f"service.checks[{index}].args[{arg_index}]",
        )


def validate_service_definition(path: Path) -> None:
    """Validate one public-safe Consul service definition example."""

    data = load_json(path)
    service = data.get("service")
    if not isinstance(service, dict):
        raise ValidationError(f"{path}: expected top-level service object")
    for field in ("name", "id"):
        value = service.get(field)
        if not isinstance(value, str):
            raise ValidationError(f"{path}: service.{field} must be a string")
        _assert_safe_text(value, path=path, field=f"service.{field}")
    _validate_tags(path, service.get("tags"))
    _validate_meta(path, service.get("meta"))
    checks = service.get("checks")
    if not isinstance(checks, list) or not checks or len(checks) > MAX_CHECKS:
        raise ValidationError(
            f"{path}: service.checks must contain 1-{MAX_CHECKS} check definitions"
        )
    for index, check in enumerate(checks):
        _validate_check(path, check, index)
    _validate_text_tree(path, data)


def candidate_files(paths: Sequence[Path]) -> list[Path]:
    """Expand directories and files into service-registration JSON examples."""

    found: list[Path] = []
    for path in paths:
        if path.is_dir():
            found.extend(sorted(path.glob("consul-*.json")))
        else:
            found.append(path)
    return found


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        default=[DEFAULT_EXAMPLE_DIR],
        help="Service registration JSON files or directories to validate.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        files = candidate_files(args.paths)
        if not files:
            raise ValidationError("no service registration JSON examples found")
        for path in files:
            validate_service_definition(path)
    except ValidationError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    sys.stdout.write(f"Validated {len(files)} service registration example(s).\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
