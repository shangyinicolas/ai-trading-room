"""Walks every settings model so the docs and the tests see every key.

``walk`` yields one row per key, nested ones included, with ``*`` standing for
a name chosen by the user (a symbol, a model, a meeting kind, a list item).
``render`` turns the rows into docs/config-reference.md.
"""

import types
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Union, get_args, get_origin

from annotated_types import Ge, Gt, Le, Lt, MaxLen, MinLen
from pydantic import BaseModel
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined

from backend.config_admin.registry import GROUPS, ConfigGroup


@dataclass(frozen=True)
class Row:
    group: str
    path: str
    info: FieldInfo

    @property
    def leaf(self) -> str:
        return self.path.split(".")[-1]


def _models(annotation: Any) -> Iterator[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation
        return
    for arg in get_args(annotation):
        yield from _models(arg)


def _is_container(annotation: Any) -> bool:
    """A dict, list or tuple of models; ``X | None`` is not one."""
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        return any(_is_container(arg) for arg in get_args(annotation))
    return origin in (dict, list, tuple, set, frozenset)


def _walk(group: str, model: type[BaseModel], prefix: str) -> Iterator[Row]:
    for name, info in model.model_fields.items():
        path = f"{prefix}{name}"
        yield Row(group, path, info)
        container = _is_container(info.annotation)
        for sub in _models(info.annotation):
            inner = f"{path}.*." if container else f"{path}."
            yield from _walk(group, sub, inner)


def walk(group: ConfigGroup) -> Iterator[Row]:
    yield from _walk(group.name, group.model, "")


def all_rows() -> Iterator[Row]:
    for group in GROUPS.values():
        yield from walk(group)


def _bounds(info: FieldInfo) -> str:
    parts: list[str] = []
    for meta in info.metadata:
        if isinstance(meta, Ge):
            parts.append(f">= {meta.ge}")
        elif isinstance(meta, Gt):
            parts.append(f"> {meta.gt}")
        elif isinstance(meta, Le):
            parts.append(f"<= {meta.le}")
        elif isinstance(meta, Lt):
            parts.append(f"< {meta.lt}")
        elif isinstance(meta, MinLen):
            parts.append(f"at least {meta.min_length} items or characters")
        elif isinstance(meta, MaxLen):
            parts.append(f"at most {meta.max_length} items or characters")
        else:
            for inner in getattr(meta, "metadata", ()):  # nested Annotated metadata
                parts.append(str(inner))
    return ", ".join(parts)


def _default(info: FieldInfo) -> str:
    if info.default is PydanticUndefined:
        return (
            "required, no default in the code; see the example file in config"
            if info.default_factory is None
            else "set by the code"
        )
    value = info.default
    if isinstance(value, BaseModel):
        return "see the keys below it"
    if isinstance(value, tuple):
        items = [str(item) for item in value]  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
        return (
            ", ".join(items)
            if len(items) <= 6
            else f"{len(items)} items, see the example file"
        )
    return "empty" if value is None else str(value)


def _applies(group: ConfigGroup, path: str) -> str:
    names = {
        "immediate": "as soon as it is saved",
        "next_meeting": "from the next meeting (a running one keeps its config)",
        "next_tick": "at the scheduler's next check, within a minute",
        "restart_backend": "after a restart (docker compose restart backend)",
        "restart_broker": "after a restart (docker compose restart broker)",
        "restart_guard": "after a restart (docker compose restart guard)",
    }
    override = group.key_applies.get(path)
    if override is not None:
        return names[override]
    return "; ".join(names[a] for a in group.applies)


def render() -> str:
    """The reference text, from the description on every settings field."""
    out = [
        "# Config reference",
        "",
        "Generated from the config models by "
        "`uv run python -m scripts.gen_config_reference`. Do not edit it by hand: "
        "run the command again after changing a model. A test checks that it is "
        "up to date.",
        "",
        "`*` in a path stands for a name you choose (a symbol, a model, a meeting "
        "kind, a list item). Keys marked [file only] are read-only on the settings "
        "page on purpose; each one says why.",
        "",
    ]
    for group in GROUPS.values():
        locked = {f.path: f for f in group.locked}
        out += [
            f"## {group.name}",
            "",
            f"Changes to this file apply: {_applies(group, '')}",
            "",
        ]
        for row in walk(group):
            lock = locked.get(row.path)
            tags = ""
            if row.path in group.hidden:
                tags = " [secret, never shown on the page, file only]"
            elif lock:
                tags = " [file only]"
            description = " ".join((row.info.description or "").split())
            out += [
                f"### {group.name}.{row.path}{tags}",
                "",
                *([description, ""] if description else []),
                f"- Default: {_default(row.info)}",
                f"- Allowed: {_bounds(row.info) or 'see the type'}",
                f"- Applies: {_applies(group, row.path)}",
            ]
            if lock:
                out.append(f"- Why it is locked: {lock.text}")
            out.append("")
    return "\n".join(out).rstrip() + "\n"


ROOT = Path(__file__).resolve().parents[2]
REFERENCE_PATH = ROOT / "docs" / "config-reference.md"


def generate() -> str:
    """The reference text as it should be committed."""
    return render()
