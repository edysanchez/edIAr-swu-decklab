"""Factory configuration loaded from ``.factory.toml``."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

CONFIG_NAME = ".factory.toml"
PRODUCT_KEYS = {"tests", "scripts"}
QUALITY_KEYS = {"advisory_command", "baseline"}


class ConfigError(ValueError):
    """Invalid factory configuration."""


@dataclass(frozen=True)
class ProductConfig:
    tests: str | None = None
    scripts: str | None = None


@dataclass(frozen=True)
class QualityConfig:
    advisory_command: tuple[str, ...] | None = None
    baseline: str | None = None


@dataclass(frozen=True)
class FactoryConfig:
    product: ProductConfig
    quality: QualityConfig = QualityConfig()
    source: Path | None = None


def _product_path(product: Mapping[str, object], key: str, path: Path) -> str | None:
    value = product.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{path}: product.{key} must be a non-empty string")
    return value.strip()


def _quality_config(payload: Mapping[str, object], path: Path) -> QualityConfig:
    raw = payload.get("quality")
    if raw is None:
        return QualityConfig()
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: 'quality' must be a table")
    quality = cast(dict[str, object], raw)
    unknown = set(quality) - QUALITY_KEYS
    if unknown:
        raise ConfigError(
            f"{path}: unknown quality keys: {', '.join(sorted(unknown))}"
        )
    command = quality.get("advisory_command")
    command_value: tuple[str, ...] | None = None
    if command is not None:
        if not isinstance(command, list):
            raise ConfigError(
                f"{path}: quality.advisory_command must be a non-empty list of strings"
            )
        parts = cast(list[object], command)
        if not parts or not all(
            isinstance(part, str) and part.strip() for part in parts
        ):
            raise ConfigError(
                f"{path}: quality.advisory_command must be a non-empty list of strings"
            )
        command_value = tuple(
            part.strip() for part in parts if isinstance(part, str)
        )
    baseline = quality.get("baseline")
    baseline_value: str | None = None
    if baseline is not None:
        if not isinstance(baseline, str) or not baseline.strip():
            raise ConfigError(
                f"{path}: quality.baseline must be a non-empty string"
            )
        baseline_value = baseline.strip()
    if (command_value is None) != (baseline_value is None):
        raise ConfigError(
            f"{path}: quality requires both advisory_command and baseline"
        )
    return QualityConfig(
        advisory_command=command_value,
        baseline=baseline_value,
    )


def load_config(root: Path) -> FactoryConfig:
    path = root / CONFIG_NAME
    if not path.is_file():
        return FactoryConfig(product=ProductConfig())
    try:
        payload = cast(
            dict[str, object],
            tomllib.loads(path.read_text(encoding="utf-8")),
        )
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: cannot read config: {exc}") from exc
    if "product" not in payload:
        raise ConfigError(f"{path}: missing [product] table")
    product = payload["product"]
    if not isinstance(product, dict):
        raise ConfigError(f"{path}: 'product' must be a table")
    product_table = cast(dict[str, object], product)
    unknown = set(product_table) - PRODUCT_KEYS
    if unknown:
        raise ConfigError(
            f"{path}: unknown product keys: {', '.join(sorted(unknown))}"
        )
    return FactoryConfig(
        product=ProductConfig(
            tests=_product_path(product_table, "tests", path),
            scripts=_product_path(product_table, "scripts", path),
        ),
        quality=_quality_config(payload, path),
        source=path,
    )
