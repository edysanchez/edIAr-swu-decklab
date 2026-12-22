"""Shared JSON and structured types for the factory modules."""

from __future__ import annotations

from typing import Dict, List, NotRequired, TypeAlias, TypedDict, Union

JsonValue: TypeAlias = Union[
    None, bool, int, float, str, List["JsonValue"], Dict[str, "JsonValue"]
]
JsonDict: TypeAlias = Dict[str, JsonValue]


class _BacklogItemRequired(TypedDict):
    id: str
    title: str
    status: str
    priority: str
    risk: str


class BacklogItem(_BacklogItemRequired, total=False):
    data_touch: bool
    milestone: str | None
    scope: str | None
    acceptance: list[str]
    oracle: list[str]
    source: str | None
    notes: str | None


class BacklogData(TypedDict):
    items: list[BacklogItem]
    wip_limit: NotRequired[int]


class OracleResult(TypedDict):
    id: str
    description: str
    expected: JsonDict
    actual: JsonDict
    status: str
    source: str
    error: NotRequired[str]
