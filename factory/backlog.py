"""Backlog loading, validation, persistence and rendering."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import sys
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import cast

import common
from common import GATES, ID_RE, MILESTONES, PRIORITIES, RISKS, STATUSES, FactoryError
from factory_types import BacklogData, BacklogItem


def backlog_path() -> Path:
    """Resolve the queue.

    Priority:
    1. FACTORY_BACKLOG, for a private or alternate queue.
    2. factory/backlog.json, the project integration.
    3. factory/backlog.example.json, the public core example.
    """
    env = os.environ.get("FACTORY_BACKLOG")
    if env:
        return Path(env).expanduser()
    local = common.FACTORY_DIR / "backlog.json"
    if local.exists():
        return local
    return common.FACTORY_DIR / "backlog.example.json"


def backlog_target() -> Path:
    """Resolve the queue target once, so aliases share one lock and one file."""
    return backlog_path().resolve()


def metrics_path() -> Path:
    env = os.environ.get("FACTORY_METRICS")
    return Path(env).expanduser() if env else common.FACTORY_DIR / "metrics.log"


def validate_backlog(data: object, name: str = "backlog") -> BacklogData:
    if not isinstance(data, dict):
        raise FactoryError(f"{name}: top-level object required")
    payload = cast(dict[str, object], data)
    items = payload.get("items")
    if not isinstance(items, list):
        raise FactoryError(f"{name}: 'items' must be a list")
    wip_limit = payload.get("wip_limit", 1)
    if isinstance(wip_limit, bool) or not isinstance(wip_limit, int) or wip_limit < 1:
        raise FactoryError(f"{name}: wip_limit must be an integer >= 1")
    seen: dict[str, str] = {}
    for index, raw_item in enumerate(cast(list[object], items)):
        if not isinstance(raw_item, dict):
            raise FactoryError(f"{name}: item {index} must be an object")
        item = cast(dict[str, object], raw_item)
        item_id = item.get("id")
        if not isinstance(item_id, str) or not ID_RE.fullmatch(item_id):
            raise FactoryError(f"{name}: invalid id at item {index}: {item_id!r}")
        key = item_id.lower()
        if key in seen:
            raise FactoryError(f"{name}: duplicate id {item_id!r} (also {seen[key]})")
        seen[key] = item_id
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            raise FactoryError(f"{name}: {item_id} needs a non-empty title")
        if item.get("status") not in STATUSES:
            raise FactoryError(
                f"{name}: {item_id} has invalid status {item.get('status')!r}"
            )
        if item.get("priority") not in PRIORITIES:
            raise FactoryError(
                f"{name}: {item_id} has invalid priority {item.get('priority')!r}"
            )
        if item.get("risk") not in RISKS:
            raise FactoryError(f"{name}: {item_id} has invalid risk {item.get('risk')!r}")
        milestone = item.get("milestone")
        if milestone is not None and milestone not in MILESTONES:
            raise FactoryError(
                f"{name}: {item_id} has invalid milestone {milestone!r}"
            )
        data_touch = item.get("data_touch", False)
        if not isinstance(data_touch, bool):
            raise FactoryError(f"{name}: {item_id} data_touch must be a boolean")
        for field in ("acceptance", "oracle"):
            value = item.get(field, [])
            if not isinstance(value, list) or not all(
                isinstance(entry, str) for entry in cast(list[object], value)
            ):
                raise FactoryError(f"{name}: {item_id} {field} must be a list of strings")
        for field in ("scope", "source", "notes"):
            value = item.get(field)
            if value is not None and not isinstance(value, str):
                raise FactoryError(f"{name}: {item_id} {field} must be a string")
    return cast(BacklogData, payload)


def _backlog_items(data: Mapping[str, object]) -> list[BacklogItem]:
    return cast(list[BacklogItem], data["items"])


def backlog_warnings(data: Mapping[str, object]) -> list[str]:
    warnings = []
    for item in _backlog_items(data):
        if (
            item.get("risk") == "T3"
            and item.get("status") == "ready"
            and not item.get("oracle")
        ):
            warnings.append(f"{item['id']}: T3 ready without oracle cases")
    return warnings


def load_backlog() -> BacklogData:
    path = backlog_path()
    if not path.exists():
        raise FactoryError(f"backlog not found: {path}")
    try:
        raw = cast(object, json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as exc:
        raise FactoryError(f"{path}: cannot read backlog: {exc}") from exc
    data = validate_backlog(raw, path.name)
    for warning in backlog_warnings(data):
        print(f"warning: {warning}", file=sys.stderr)
    return data


def save_backlog(data: Mapping[str, object]) -> None:
    path = backlog_path()
    target = backlog_target()
    tmp: Path | None = None
    try:
        mode = target.stat().st_mode & 0o777 if target.exists() else 0o644
        with tempfile.NamedTemporaryFile(
            "w",
            dir=target.parent,
            prefix=f".{target.name}.",
            delete=False,
            encoding="utf-8",
        ) as handle:
            tmp = Path(handle.name)
            handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, target)
        tmp = None
        try:
            dir_fd = os.open(target.parent, os.O_RDONLY)
        except OSError:
            dir_fd = -1
        if dir_fd >= 0:
            try:
                try:
                    os.fsync(dir_fd)
                except OSError:
                    pass
            finally:
                os.close(dir_fd)
    except OSError as exc:
        if tmp is not None and tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise FactoryError(f"{path}: cannot save backlog: {exc}") from exc


def find_item(data: Mapping[str, object], item_id: str) -> BacklogItem:
    items = _backlog_items(data)
    for item in items:
        if item["id"] == item_id:
            return item
    lowered = item_id.lower()
    for item in items:
        if item["id"].lower() == lowered:
            return item
    raise FactoryError(f"unknown item: {item_id}")


def wip_items(data: Mapping[str, object]) -> list[BacklogItem]:
    return [
        item
        for item in _backlog_items(data)
        if item.get("status") in {"doing", "review"}
    ]


def process_label(item: Mapping[str, object]) -> str:
    risk = str(item.get("risk", ""))
    label = str(GATES.get(risk, {}).get("label", "unknown"))
    text = f"{label} ({risk})"
    if item.get("data_touch"):
        text += " + data"
    return text


def milestone_label(item: Mapping[str, object]) -> str:
    milestone = item.get("milestone")
    if not isinstance(milestone, str) or not milestone:
        return "—"
    return MILESTONES.get(milestone, "—")


def _priority_rank(item: BacklogItem) -> int:
    priority = item.get("priority")
    return PRIORITIES.get(priority, 99) if isinstance(priority, str) else 99


def render_list(data: Mapping[str, object], show_all: bool = False) -> str:
    items = _backlog_items(data)
    if not show_all:
        items = [item for item in items if item.get("status") == "ready"]
    ordered = sorted(
        items,
        key=lambda item: (_priority_rank(item), item["id"]),
    )
    headers = ["ID", "STATUS", "PRIORITY", "PROCESS", "MILESTONE", "TITLE"]
    rows = [
        [
            item["id"],
            str(item.get("status", "")),
            str(item.get("priority", "")),
            process_label(item),
            milestone_label(item),
            str(item.get("title", "")),
        ]
        for item in ordered
    ]
    widths = [
        max([len(headers[column])] + [len(row[column]) for row in rows])
        for column in range(5)
    ]
    lines = [
        "  ".join(headers[column].ljust(widths[column]) for column in range(5))
        + "  "
        + headers[5]
    ]
    for row in rows:
        lines.append(
            "  ".join(row[column].ljust(widths[column]) for column in range(5))
            + "  "
            + row[5]
        )
    wip = wip_items(data)
    lines += ["", f"WIP: {len(wip)}/{data.get('wip_limit', 1)}"]
    return "\n".join(lines)


def render_item(item: Mapping[str, object]) -> str:
    lines = [
        f"## {item['id']} — {item['title']}",
        "",
        f"- Status: {item.get('status')}",
        f"- Priority: {item.get('priority')}",
        f"- Process: {process_label(item)}",
        f"- Milestone: {milestone_label(item)}",
    ]
    if item.get("data_touch"):
        lines.append("- Data: yes")
    lines += [
        f"- Source: {item.get('source', '—')}",
        "",
        "### Scope",
        "",
        str(item.get("scope", "—")),
        "",
        "### Acceptance",
        "",
    ]
    acceptance = cast(list[object], item.get("acceptance", []))
    for entry in acceptance:
        lines.append(f"- [ ] {entry}")
    oracle = cast(list[object], item.get("oracle", []))
    if oracle:
        lines += ["", "### Oracle cases", ""]
        lines += [f"- `{case}`" for case in oracle]
    if item.get("notes"):
        lines += ["", "### Notes", "", str(item["notes"])]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------


def ensure_mutable_backlog() -> None:
    example = (common.FACTORY_DIR / "backlog.example.json").resolve()
    if backlog_target() == example:
        raise FactoryError(
            "factory/backlog.example.json is a template; "
            "copy it to factory/backlog.json or set FACTORY_BACKLOG"
        )


def ensure_backlog_writable() -> None:
    path = backlog_target()
    if not path.parent.exists() or not os.access(path.parent, os.W_OK):
        raise FactoryError(f"backlog directory is not writable: {path.parent}")
    if path.exists() and not os.access(path, os.W_OK):
        raise FactoryError(f"backlog is not writable: {path}")


@contextlib.contextmanager
def backlog_lock() -> Iterator[None]:
    lock_path = backlog_target().parent / ".factory-backlog.lock"
    with lock_path.open("a+", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("waiting for backlog lock...", file=sys.stderr)
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
