#!/usr/bin/env python3
"""Tiny software-factory CLI entrypoint."""

from __future__ import annotations

from cli import main
from common import EXIT_ERROR, EXIT_FAIL, EXIT_NOT_RUN, EXIT_PASS, ROOT, FactoryError

__all__ = [
    "EXIT_ERROR",
    "EXIT_FAIL",
    "EXIT_NOT_RUN",
    "EXIT_PASS",
    "FactoryError",
    "ROOT",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
