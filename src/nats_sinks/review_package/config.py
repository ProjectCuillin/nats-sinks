# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Configuration for the disabled-by-default review package writer."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ReviewPackageDuplicatePolicy = Literal["skip_existing", "fail"]


class ReviewPackageSinkConfig(BaseModel):
    """Validated review package writer configuration."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["review_package"] = "review_package"
    enabled: bool = False
    directory: Path
    duplicate_policy: ReviewPackageDuplicatePolicy = "skip_existing"
    create_directory: bool = True
    fsync: bool = True
    include_payload: bool = True
    max_payload_bytes: int = Field(default=16 * 1024 * 1024, ge=0, le=512 * 1024 * 1024)
    pretty: bool = True

    @field_validator("directory")
    @classmethod
    def validate_directory(cls, value: Path) -> Path:
        """Reject empty directory values."""

        if str(value).strip() == "":
            raise ValueError("sink.directory must not be empty")
        return value

    @model_validator(mode="after")
    def require_explicit_enablement(self) -> ReviewPackageSinkConfig:
        """Keep the package writer disabled unless operators explicitly enable it."""

        if not self.enabled:
            raise ValueError("review_package sink requires enabled=true")
        return self
