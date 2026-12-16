#!/usr/bin/env python3
"""Shared JSON type aliases for the SWU review scripts."""

from typing import Dict, List, TypeAlias, Union

JsonValue: TypeAlias = Union[
    None, bool, int, float, str, List["JsonValue"], Dict[str, "JsonValue"]
]
JsonDict: TypeAlias = Dict[str, JsonValue]
