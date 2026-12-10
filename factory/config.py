"""Factory configuration loaded from ``.factory.toml``."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

CONFIG_NAME = ".factory.toml"
PRODUCT_KEYS = {"tests", "scripts"}


class ConfigError(ValueError):
    """Invalid factory configuration."""


@dataclass(frozen=True)
class ProductConfig:
    tests: str | None = None
    scripts: str | None = None


@dataclass(frozen=True)
class FactoryConfig:
    product: ProductConfig
    source: Path | None = None


def _product_path(product: dict[str, Any], key: str, path: Path) -> str | None:
    value = product.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{path}: product.{key} must be a non-empty string")
    return value.strip()


def load_config(root: Path) -> FactoryConfig:
    path = root / CONFIG_NAME
    if not path.is_file():
        return FactoryConfig(product=ProductConfig())
    try:
        payload: dict[str, Any] = tomllib.loads(
            path.read_text(encoding="utf-8")
        )
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: cannot read config: {exc}") from exc
    if "product" not in payload:
        raise ConfigError(f"{path}: missing [product] table")
    product = payload["product"]
    if not isinstance(product, dict):
        raise ConfigError(f"{path}: 'product' must be a table")
    product_table = cast(dict[str, Any], product)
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
        source=path,
    )
