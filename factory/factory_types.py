"""Shared JSON and structured types for the factory modules."""

from __future__ import annotations

from typing import Dict, List, NotRequired, TypeAlias, TypedDict, Union

JsonValue: TypeAlias = Union[
    None, bool, int, float, str, List["JsonValue"], Dict[str, "JsonValue"]
]
JsonDict: TypeAlias = Dict[str, JsonValue]


class BacklogItem(TypedDict):
    id: str
    title: str
    status: str
    priority: str
    risk: str
    data_touch: NotRequired[bool]
    milestone: NotRequired[str | None]
    scope: NotRequired[str | None]
    acceptance: NotRequired[list[str]]
    oracle: NotRequired[list[str]]
    source: NotRequired[str | None]
    notes: NotRequired[str | None]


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
