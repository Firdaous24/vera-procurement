"""Cells written in the CSV exports."""

from __future__ import annotations

from typing import Any


def safe_cell(value: Any) -> Any:
    """Keep a spreadsheet from running a cell that looks like a formula."""

    if isinstance(value, str) and value.lstrip()[:1] in {"=", "+", "-", "@"}:
        return f"'{value}"
    if isinstance(value, str) and value[:1] in {"\t", "\r", "\n"}:
        return f"'{value}"
    return value
