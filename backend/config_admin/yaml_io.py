"""Read and write config YAML so a save keeps the file's comments and layout."""

import copy
import io
import os
import re
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from backend.config_admin.registry import example_path, local_path


def read_values(config_dir: Path, name: str) -> tuple[dict[str, Any], bool]:
    """The file's plain data and whether the local file exists.

    Without a local file the example file's values are shown.
    """
    local = local_path(config_dir, name)
    path = local if local.is_file() else example_path(config_dir, name)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data, local.is_file()


def _yaml() -> YAML:
    handler = YAML(typ="rt")
    handler.preserve_quotes = True
    handler.width = 4096
    handler.indent(mapping=2, sequence=4, offset=2)  # the repo's '  - ' style
    handler.representer.add_representer(
        type(None),
        lambda rep, _: rep.represent_scalar("tag:yaml.org,2002:null", "null"),
    )
    return handler


_TIME = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")
"""Unquoted, YAML 1.1 reads 15:45 as the number 945 (base 60)."""


def _looks_numeric(text: str) -> bool:
    try:
        Decimal(text)
    except ArithmeticError:
        return False
    return True


def _scalar(node: Any, value: Any) -> Any:
    is_scalar_node = node is not None and not isinstance(
        node, (CommentedMap, CommentedSeq)
    )
    if is_scalar_node and str(node) == str(value):
        return node  # unchanged: keep its quoting style
    # Numbers the models keep as Decimal travel as strings and are written
    # quoted, like the hand-written files ("0.02"), so they never become floats.
    if isinstance(value, Decimal) or (
        isinstance(value, str) and (_looks_numeric(value) or _TIME.match(value))
    ):
        return DoubleQuotedScalarString(str(value))
    if isinstance(value, str) and isinstance(node, DoubleQuotedScalarString):
        return DoubleQuotedScalarString(value)
    return value


def _flow(node: Any) -> bool:
    return isinstance(node, (CommentedMap, CommentedSeq)) and bool(node.fa.flow_style())


def _set_flow(node: Any) -> None:
    if isinstance(node, (CommentedMap, CommentedSeq)):
        node.fa.set_flow_style()
        for inner in node.values() if isinstance(node, CommentedMap) else node:
            _set_flow(inner)


def _merge(node: Any, value: Any) -> Any:
    if isinstance(value, dict):
        target = node if isinstance(node, CommentedMap) else CommentedMap()
        for key in [k for k in target if k not in value]:
            del target[key]
        for key, item in value.items():
            target[key] = _merge(target.get(key), item)
        return target
    if isinstance(value, list):
        # Items merge by position, so comments on items that did not change
        # survive; items past the old end copy the old list's flow style.
        seq = node if isinstance(node, CommentedSeq) else CommentedSeq()
        flow_items = any(_flow(item) for item in seq)
        del seq[len(value) :]
        for index, item in enumerate(value):
            if index < len(seq):
                seq[index] = _merge(seq[index], item)
            else:
                merged = _merge(None, item)
                if flow_items:
                    _set_flow(merged)
                seq.append(merged)
        return seq
    return _scalar(node, value)


def render_update(source_text: str, values: dict[str, Any]) -> str:
    """``source_text`` with its data replaced by ``values``, comments kept."""
    handler = _yaml()
    document = handler.load(source_text) or CommentedMap()
    merged = _merge(document, values)
    out = io.StringIO()
    handler.dump(merged, out)
    return out.getvalue()


def _sync_folder(folder: Path) -> None:
    """Make the rename itself durable where the OS allows opening a folder
    (POSIX); Windows cannot, and its rename is journaled by NTFS."""
    if os.name == "nt":
        return
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_atomic(path: Path, text: str) -> None:
    """Write via a temp file in the same folder, so a crash leaves no half file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())  # the data is on disk before the rename
        os.replace(temp, path)
        _sync_folder(path.parent)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


MISSING: Any = object()
"""Returned by ``get_path`` when a path is absent (None is a real value)."""


def get_path(values: Any, path: str) -> Any:
    """The value at a dotted ``path``, or ``MISSING``."""
    node = values
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return MISSING
        node = node[key]  # pyright: ignore[reportUnknownVariableType]
    return node  # pyright: ignore[reportUnknownVariableType]


def with_hidden(
    current: dict[str, Any], values: dict[str, Any], hidden: tuple[str, ...]
) -> dict[str, Any]:
    """A copy of ``values`` where each hidden path the page did not send is taken
    from ``current``, so a save never drops or rewrites a hidden value. A path
    whose parent section is missing from ``values`` stays missing."""
    result = copy.deepcopy(values)
    for path in hidden:
        *parents, leaf = path.split(".")
        found = get_path(current, path)
        node: Any = result
        for key in parents:
            node = node.get(key) if isinstance(node, dict) else None
        if found is not MISSING and isinstance(node, dict) and leaf not in node:
            node[leaf] = copy.deepcopy(found)
    return result


def redact_text(text: str, hidden: tuple[str, ...]) -> str:
    """The file text without the hidden paths: what history stores, so a hidden
    value (an account id, a contact) never lands in the history table."""
    if not hidden:
        return text
    handler = _yaml()
    document = handler.load(text)
    if not isinstance(document, CommentedMap):
        return text
    for path in hidden:
        *parents, leaf = path.split(".")
        node: Any = document
        for key in parents:
            node = node.get(key) if isinstance(node, CommentedMap) else None
        if isinstance(node, CommentedMap):
            node.pop(leaf, None)
    out = io.StringIO()
    handler.dump(document, out)
    return out.getvalue()


def redact(values: dict[str, Any], hidden: tuple[str, ...]) -> dict[str, Any]:
    """A copy of ``values`` without the dotted paths in ``hidden``."""
    result = dict(values)
    for path in hidden:
        *parents, leaf = path.split(".")
        node: Any = result
        for key in parents:
            child = node.get(key) if isinstance(node, dict) else None
            if not isinstance(child, dict):
                node = None
                break
            node[key] = dict(child)
            node = node[key]
        if isinstance(node, dict):
            node.pop(leaf, None)
    return result
