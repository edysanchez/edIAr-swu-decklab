"""Shared JSON and structured types for the factory modules."""

from __future__ import annotations

from typing import Dict, List, TypeAlias, TypedDict, Union

JsonValue: TypeAlias = Union[
    None, bool, int, float, str, List["JsonValue"], Dict[str, "JsonValue"]
]
JsonDict: TypeAlias = Dict[str, JsonValue]


class BacklogItem(TypedDict, total=False):
    id: str
    title: str
    status: str
    priority: str
    risk: str
    data_touch: bool
    milestone: str | None
    scope: str
    acceptance: list[str]
    oracle: list[str]
    source: str
    notes: str


class BacklogData(TypedDict, total=False):
    wip_limit: int
    items: list[BacklogItem]


class OracleResult(TypedDict, total=False):
    id: str
    description: str
    expected: JsonDict
    actual: JsonDict
    status: str
    source: str
    error: str
