# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
from http import HTTPStatus
from pathlib import Path

from nats_sinks.console.api import ConsoleApiState, api_response_for_request
from nats_sinks.console.auth import ROLE_SECURITY_ADMIN, ROLE_VIEWER, ConsoleAuthStore
from nats_sinks.console.classification import (
    active_classification_banner,
    classification_catalog_public_dict,
    load_classification_catalog,
)
from nats_sinks.console.config import (
    CLASSIFICATION_NOT_CONFIGURED_LABEL,
    CONSOLE_CONFIG_SCHEMA,
    ClassificationSelectionConfig,
    ConsoleConfig,
)

ADMIN_PASSWORD = "CorrectHorseBatteryStaple1"  # noqa: S105 - deterministic test credential.
VIEWER_PASSWORD = "ViewerPassword1234"  # noqa: S105 - deterministic test credential.
SECRET_SENTINELS = (
    "SECRET_SENTINEL_PASSWORD",
    "SECRET_SENTINEL_TOKEN",
    "SECRET_SENTINEL_PRIVATE_KEY",
    "SECRET_SENTINEL_PAYLOAD",
    "SECRET_SENTINEL_DSN",
    "SECRET_SENTINEL_RAW_SUBJECT",
)


def _config(tmp_path: Path | None = None, **overrides: object) -> ConsoleConfig:
    payload: dict[str, object] = {"schema": CONSOLE_CONFIG_SCHEMA}
    if tmp_path is not None:
        payload["database_path"] = tmp_path / "console.db"
    payload.update(overrides)
    return ConsoleConfig.model_validate(payload)


def _state(tmp_path: Path, config: ConsoleConfig) -> ConsoleApiState:
    store = ConsoleAuthStore(config)
    store.create_first_admin(username="admin", password=ADMIN_PASSWORD, now=10)
    store.create_user(username="viewer", password=VIEWER_PASSWORD, role=ROLE_VIEWER, now=11)
    return ConsoleApiState(config=config, config_path=tmp_path / "console.json", auth_store=store)


def _login(
    state: ConsoleApiState,
    *,
    username: str = "admin",
    password: str = ADMIN_PASSWORD,
):
    return api_response_for_request(
        state,
        "/api/v1/auth/login",
        method="POST",
        body=json.dumps({"username": username, "password": password}).encode("utf-8"),
    )


def _auth_headers(login_result) -> dict[str, str]:
    cookie = login_result.headers["Set-Cookie"].split(";", maxsplit=1)[0]
    return {"Cookie": cookie, "X-CSRF-Token": login_result.headers["X-CSRF-Token"]}


def test_packaged_classification_seed_loads_and_contains_no_source_refs() -> None:
    catalog = load_classification_catalog()
    rendered = catalog.model_dump(mode="json", by_alias=True)

    assert catalog.schema_name == "nats_sinks.console.classification_profiles.v1"
    assert "sourceRefs" not in json.dumps(rendered, ensure_ascii=False)
    assert {"US", "GB", "NL", "UA"}.issubset(catalog.countries)


def test_packaged_seed_rows_have_required_fields_and_valid_colors() -> None:
    catalog = load_classification_catalog()

    assert "NOMINAL_DATA" in catalog.generic_levels
    for country in catalog.countries.values():
        assert country.nominal_data is not None
        for row in country.levels:
            values = dict(zip(catalog.level_fields, row, strict=False))
            assert values["generic"]
            assert values["local"]
            assert values["bg"].startswith("#")
            assert values["fg"].startswith("#")


def test_selecting_country_and_framework_profiles_derives_expected_labels() -> None:
    examples = [
        ({"framework": "country", "country_code": "US", "generic_level": "SECRET"}, "SECRET"),
        (
            {"framework": "country", "country_code": "NL", "generic_level": "SECRET"},
            "STAATSGEHEIM GEHEIM",
        ),
        (
            {
                "framework": "country",
                "country_code": "GB",
                "generic_level": "CONTROLLED_UNCLASSIFIED",
            },
            "OFFICIAL-SENSITIVE",
        ),
        ({"framework": "NATO", "generic_level": "SECRET"}, "NATO SECRET"),
        ({"framework": "EU", "generic_level": "SECRET"}, "SECRET UE / EU SECRET"),
    ]
    for raw, expected in examples:
        config = _config(classification=raw)

        banner = active_classification_banner(config)

        assert banner.display_text == expected
        assert banner.label == expected
        assert banner.source == "config"


def test_nominal_data_and_tlp_overlays_are_derived() -> None:
    config = _config(
        classification={
            "framework": "country",
            "country_code": "NL",
            "generic_level": "SECRET",
            "nominal_data": True,
            "tlp": "TLP:AMBER",
            "handling": ["NL EYES ONLY"],
            "releasability": ["NATO", "EU"],
        }
    )

    banner = active_classification_banner(config)

    assert banner.nominal_data is True
    assert banner.nominal_data_label == "Persoonsgegevens"
    assert banner.tlp == "TLP:AMBER"
    assert banner.handling == ("NL EYES ONLY",)
    assert banner.releasability == ("NATO", "EU")


def test_cli_overrides_beat_environment_and_config() -> None:
    config = _config(
        classification={"framework": "country", "country_code": "US", "generic_level": "SECRET"}
    )
    env = {
        "NATS_SINKS_CONSOLE_CLASSIFICATION_FRAMEWORK": "country",
        "NATS_SINKS_CONSOLE_CLASSIFICATION_COUNTRY": "GB",
        "NATS_SINKS_CONSOLE_CLASSIFICATION_GENERIC": "CONTROLLED_UNCLASSIFIED",
    }
    cli = ClassificationSelectionConfig(
        framework="country",
        country_code="NL",
        generic_level="SECRET",
    )

    banner = active_classification_banner(config, cli_selection=cli, environ=env)

    assert banner.display_text == "STAATSGEHEIM GEHEIM"
    assert banner.source == "cli"


def test_environment_overrides_config() -> None:
    config = _config(
        classification={"framework": "country", "country_code": "US", "generic_level": "SECRET"}
    )
    env = {
        "NATS_SINKS_CONSOLE_CLASSIFICATION_FRAMEWORK": "country",
        "NATS_SINKS_CONSOLE_CLASSIFICATION_COUNTRY": "GB",
        "NATS_SINKS_CONSOLE_CLASSIFICATION_GENERIC": "CONTROLLED_UNCLASSIFIED",
    }

    banner = active_classification_banner(config, environ=env)

    assert banner.display_text == "OFFICIAL-SENSITIVE"
    assert banner.source == "env"


def test_invalid_selection_fails_closed() -> None:
    config = _config(
        classification={"framework": "country", "country_code": "XX", "generic_level": "SECRET"}
    )

    banner = active_classification_banner(config)

    assert banner.label == CLASSIFICATION_NOT_CONFIGURED_LABEL
    assert banner.warning == "Review local console classification configuration"


def test_public_banner_endpoint_is_available_before_login_and_safe(tmp_path: Path) -> None:
    config = _config(
        tmp_path,
        classification={"framework": "country", "country_code": "NL", "generic_level": "SECRET"},
    )
    state = _state(tmp_path, config)

    result = api_response_for_request(state, "/api/v1/classification/banner")

    assert result.status is HTTPStatus.OK
    assert result.payload["display_text"] == "STAATSGEHEIM GEHEIM"
    rendered = json.dumps(result.payload, sort_keys=True)
    assert "catalog_path" not in rendered
    assert "sourceRefs" not in rendered
    for marker in SECRET_SENTINELS:
        assert marker not in rendered


def test_active_endpoint_requires_authentication(tmp_path: Path) -> None:
    config = _config(tmp_path)
    state = _state(tmp_path, config)

    result = api_response_for_request(state, "/api/v1/classification/active")

    assert result.status is HTTPStatus.UNAUTHORIZED


def test_catalog_endpoint_requires_security_admin(tmp_path: Path) -> None:
    config = _config(tmp_path)
    state = _state(tmp_path, config)
    viewer_login = _login(state, username="viewer", password=VIEWER_PASSWORD)

    viewer = api_response_for_request(
        state,
        "/api/v1/classification/catalog",
        headers=_auth_headers(viewer_login),
    )

    assert viewer.status is HTTPStatus.FORBIDDEN

    admin_login = _login(state)
    admin = api_response_for_request(
        state,
        "/api/v1/classification/catalog",
        headers=_auth_headers(admin_login),
    )

    assert admin.status is HTTPStatus.OK
    assert admin.payload["schema"] == "nats_sinks.console.classification_catalog.v1"
    assert admin.payload["catalog"]["countries"]["NL"]["country"] == "Netherlands"
    assert "sourceRefs" not in json.dumps(admin.payload, ensure_ascii=False)
    assert ROLE_SECURITY_ADMIN == "security_admin"


def test_catalog_public_dict_never_contains_source_refs() -> None:
    rendered = classification_catalog_public_dict()

    assert "sourceRefs" not in json.dumps(rendered, ensure_ascii=False)
