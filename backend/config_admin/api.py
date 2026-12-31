"""The settings page API under /api/config."""

import asyncio
import copy
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.auth import Session
from backend.config_admin import roles_admin
from backend.config_admin.checks import (
    ConfigInvalid,
    FieldError,
    Loosening,
    loosenings,
    validate_group,
)
from backend.config_admin.prompts import (
    PromptOut,
    read_prompt,
    restore_default,
    save_prompt,
)
from backend.config_admin.registry import (
    GROUPS,
    Applies,
    example_path,
    local_path,
)
from backend.config_admin.roles_admin import NewRoleIn
from backend.config_admin.yaml_io import (
    get_path,
    read_values,
    redact,
    redact_text,
    render_update,
    with_hidden,
    write_atomic,
)
from backend.services import AppServices
from core.secrets import Secrets
from meeting.config import StageKind
from meeting.store import ConfigVersion

_PROMPT_PREFIX = "prompt:"
_log = logging.getLogger(__name__)


class LockedOut(BaseModel):
    path: str
    reason: str
    text: str


class ConfigGroupOut(BaseModel):
    name: str
    editable: bool
    applies: list[Applies]
    key_applies: dict[str, Applies]
    """Fields that take effect differently from the group's ``applies``."""
    locked: list[LockedOut]
    """Fields shown read-only on purpose: file-only (registry.py)."""
    configured: bool
    """False when config/local/<name>.yaml is missing; the example is shown."""
    json_schema: dict[str, Any]
    values: dict[str, Any]


class SecretStatusOut(BaseModel):
    name: str
    is_set: bool


class ConfigOptionsOut(BaseModel):
    models: list[str]
    model_providers: dict[str, str]
    """Who serves each priced model (pricing.yaml ``provider``, else anthropic)."""
    mcp_servers: list[str]
    skills: list[str]
    role_ids: list[str]
    stage_kinds: list[str]


class ConfigOverviewOut(BaseModel):
    groups: list[ConfigGroupOut]
    secrets: list[SecretStatusOut]
    options: ConfigOptionsOut


class ConfigSaveIn(BaseModel):
    values: dict[str, Any]
    confirm_loosening: bool = False


class RollbackIn(BaseModel):
    confirm_loosening: bool = False


class ConfigErrorsOut(BaseModel):
    errors: list[FieldError]


class LooseningOut(BaseModel):
    loosenings: list[Loosening]


class ConfigVersionOut(BaseModel):
    version_id: int
    saved_at: datetime
    changes: list[str]


class PromptIn(BaseModel):
    text: str


def _services(request: Request) -> AppServices:
    services: AppServices = request.app.state.services
    if services.config_dir is None or services.project_root is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "settings are off")
    return services


def _dirs(services: AppServices) -> tuple[Path, Path]:
    assert services.config_dir is not None
    assert services.project_root is not None
    return services.config_dir, services.project_root


def _strip_hidden(schema: dict[str, Any], hidden: tuple[str, ...]) -> dict[str, Any]:
    """The JSON schema without the hidden paths, so the page draws no input for a
    value it never receives (a save fills it in from the file)."""
    schema = copy.deepcopy(schema)
    defs: dict[str, Any] = schema.get("$defs", {})

    def follow(node: dict[str, Any]) -> dict[str, Any] | None:
        options = node.get("anyOf", [node])
        for option in options:
            ref = option.get("$ref")
            if isinstance(ref, str):
                option = defs.get(ref.rsplit("/", 1)[-1], option)
            if "properties" in option:
                return option
        return None

    for path in hidden:
        *parents, leaf = path.split(".")
        node: dict[str, Any] | None = schema
        for key in parents:
            child = (node or {}).get("properties", {}).get(key)
            node = follow(child) if isinstance(child, dict) else None
        if node is not None:
            node.get("properties", {}).pop(leaf, None)
            required = node.get("required")
            if isinstance(required, list) and leaf in required:
                required.remove(leaf)
    return schema


def _group_out(config_dir: Path, name: str) -> ConfigGroupOut:
    group = GROUPS[name]
    values, configured = read_values(config_dir, name)
    return ConfigGroupOut(
        name=name,
        editable=group.editable,
        applies=list(group.applies),
        key_applies=dict(group.key_applies),
        locked=[
            LockedOut(path=f.path, reason=f.reason, text=f.text)
            for f in group.locked
            if f.path not in group.hidden
        ],
        configured=configured,
        json_schema=_strip_hidden(group.model.model_json_schema(), group.hidden),
        values=redact(values, group.hidden),
    )


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            out |= _flatten(item, f"{prefix}{key}.")
        return out or {prefix.rstrip("."): {}}
    if isinstance(value, list):
        out = {}
        for index, item in enumerate(value):
            out |= _flatten(item, f"{prefix}{index}.")
        return out or {prefix.rstrip("."): []}
    return {prefix.rstrip("."): value}


def _changes(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    old, new = _flatten(before), _flatten(after)
    return sorted(
        key for key in old.keys() | new.keys() if str(old.get(key)) != str(new.get(key))
    )


def _invalid(error: ConfigInvalid) -> JSONResponse:
    return JSONResponse(
        ConfigErrorsOut(errors=error.errors).model_dump(),
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


def _refuse_locked(
    config_dir: Path,
    name: str,
    current: dict[str, Any] | None,
    values: dict[str, Any],
) -> None:
    """403 when a save changes a field only the file may change.

    Locked paths, hidden ones included, are compared with the file's own values,
    so sending one in the payload cannot change it. ``current`` is None when the
    current file is invalid; the example's values are the reference then.
    """
    locked = GROUPS[name].locked_paths
    if not locked:
        return
    reference: dict[str, Any] = (
        current
        if current is not None
        else yaml.safe_load(example_path(config_dir, name).read_text(encoding="utf-8"))
        or {}
    )
    changed = sorted(
        path
        for path in locked
        if str(get_path(values, path)) != str(get_path(reference, path))
    )
    if changed:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"{', '.join(changed)} cannot be changed here; edit the file",
        )


def _editable(name: str) -> None:
    if name not in GROUPS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no config {name}")
    if not GROUPS[name].editable:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"{name} is read-only")


async def save_group(
    services: AppServices,
    name: str,
    values: dict[str, Any],
    new_text: str | None,
    *,
    confirm_loosening: bool,
) -> ConfigGroupOut | JSONResponse:
    """Validate, check loosening, write, record and reload one group.

    ``new_text`` is the exact file to write (a rollback); None renders
    ``values`` into the current file, keeping its comments.
    """
    config_dir, root = _dirs(services)
    group = GROUPS[name]
    local = local_path(config_dir, name)
    before_text = local.read_text(encoding="utf-8") if local.is_file() else None
    # read_values falls back to the example when the file is missing, so a
    # first save is checked for loosening against the example's values.
    old_values, _ = read_values(config_dir, name)
    # The page never sees hidden values, so a payload without them keeps the
    # file's own; one that carries a different value is refused below.
    values = with_hidden(old_values, values, group.hidden)
    try:
        model = validate_group(root, config_dir, name, values)
    except ConfigInvalid as error:
        return _invalid(error)
    try:
        old_model = group.model.model_validate(old_values)
    except ValueError:
        old_model = None  # an invalid file: every change needs confirmation
    _refuse_locked(config_dir, name, old_values if old_model else None, values)
    loose = loosenings(name, old_model, model)
    if loose and not confirm_loosening:
        return JSONResponse(
            LooseningOut(loosenings=loose).model_dump(),
            status_code=status.HTTP_409_CONFLICT,
        )
    source = before_text or example_path(config_dir, name).read_text(encoding="utf-8")
    after_text = new_text if new_text is not None else render_update(source, values)
    try:
        # What reaches the disk is what the backend will read: check that too.
        validate_group(root, config_dir, name, yaml.safe_load(after_text) or {})
    except ConfigInvalid as error:
        return _invalid(error)
    await asyncio.to_thread(write_atomic, local, after_text)
    if services.live is not None:
        try:
            await services.live.reload(name)
        except Exception as error:
            # The next start would read the same file, so undo the save.
            _log.exception("could not reload %s; undoing the save", name)
            await asyncio.to_thread(_restore, local, before_text)
            try:
                await services.live.reload(name)
            except Exception:
                _log.exception("could not reload %s after undoing", name)
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                f"not saved: the backend could not load it ({error})",
            ) from error
    # History keeps the file without its hidden values (an account id, a contact).
    await services.store.record_config_version(
        name,
        None if before_text is None else redact_text(before_text, group.hidden),
        redact_text(after_text, group.hidden),
        _changes(old_values, values),
        services.lists.clock.now(),
    )
    return _group_out(config_dir, name)


def _restore(local: Path, before_text: str | None) -> None:
    if before_text is None:
        local.unlink(missing_ok=True)
    else:
        write_atomic(local, before_text)


def _version_out(version: ConfigVersion) -> ConfigVersionOut:
    return ConfigVersionOut(
        version_id=version.version_id,
        saved_at=version.saved_at,
        changes=version.changes,
    )


def config_router(secrets: Secrets) -> APIRouter:
    router = APIRouter(prefix="/api/config")

    @router.get("")
    async def overview(request: Request, _: Session) -> ConfigOverviewOut:  # pyright: ignore[reportUnusedFunction]
        services = _services(request)
        config_dir, root = _dirs(services)
        pricing, _configured = read_values(config_dir, "pricing")
        return ConfigOverviewOut(
            groups=[_group_out(config_dir, name) for name in GROUPS],
            secrets=[
                SecretStatusOut(
                    name=field.validation_alias
                    if isinstance(field.validation_alias, str)
                    else name,
                    is_set=getattr(secrets, name) is not None,
                )
                for name, field in Secrets.model_fields.items()
            ],
            options=ConfigOptionsOut(
                models=sorted(pricing.get("models", {})),
                model_providers={
                    model: str((price or {}).get("provider", "anthropic"))
                    for model, price in pricing.get("models", {}).items()
                },
                mcp_servers=[*services.runner.data_servers, "broker-readonly"],
                skills=sorted(p.stem for p in (root / "skills").glob("*.md")),
                role_ids=[role.id for role in services.roles.roles],
                stage_kinds=[kind.value for kind in StageKind],
            ),
        )

    @router.get("/history/{target}")
    async def history(  # pyright: ignore[reportUnusedFunction]
        target: str, request: Request, _: Session
    ) -> list[ConfigVersionOut]:
        versions = await _services(request).store.config_versions(target)
        return [_version_out(v) for v in versions]

    @router.post("/rollback/{version_id}", response_model=None)
    async def rollback(  # pyright: ignore[reportUnusedFunction]
        version_id: int, body: RollbackIn, request: Request, _: Session
    ) -> ConfigGroupOut | PromptOut | JSONResponse:
        services = _services(request)
        root = _dirs(services)[1]
        version = await services.store.config_version(version_id)
        if version is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such version")
        async with services.config_lock:
            now = services.lists.clock.now()
            if version.target.startswith(_PROMPT_PREFIX):
                key = version.target.removeprefix(_PROMPT_PREFIX)
                try:
                    if version.before_text is None:
                        return await restore_default(
                            root, services.store, services.roles, key, now
                        )
                    return await save_prompt(
                        root,
                        services.store,
                        services.roles,
                        key,
                        version.before_text,
                        now,
                    )
                except KeyError as error:
                    raise HTTPException(
                        status.HTTP_404_NOT_FOUND, f"no prompt {key}"
                    ) from error
            _editable(version.target)
            if version.before_text is None:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "this save created the file; edit it instead of rolling back",
                )
            values = yaml.safe_load(version.before_text) or {}
            return await save_group(
                services,
                version.target,
                values,
                # Stored texts lack hidden values: render them into the file.
                None if GROUPS[version.target].hidden else version.before_text,
                confirm_loosening=body.confirm_loosening,
            )

    @router.get("/prompts/{key}")
    async def get_prompt(key: str, request: Request, _: Session) -> PromptOut:  # pyright: ignore[reportUnusedFunction]
        services = _services(request)
        try:
            return read_prompt(_dirs(services)[1], services.roles, key)
        except KeyError as error:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"no prompt {key}"
            ) from error

    @router.put("/prompts/{key}")
    async def put_prompt(  # pyright: ignore[reportUnusedFunction]
        key: str, body: PromptIn, request: Request, _: Session
    ) -> PromptOut:
        services = _services(request)
        async with services.config_lock:
            try:
                return await save_prompt(
                    _dirs(services)[1],
                    services.store,
                    services.roles,
                    key,
                    body.text,
                    services.lists.clock.now(),
                )
            except KeyError as error:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND, f"no prompt {key}"
                ) from error

    @router.delete("/prompts/{key}")
    async def delete_prompt(key: str, request: Request, _: Session) -> PromptOut:  # pyright: ignore[reportUnusedFunction]
        services = _services(request)
        async with services.config_lock:
            try:
                return await restore_default(
                    _dirs(services)[1],
                    services.store,
                    services.roles,
                    key,
                    services.lists.clock.now(),
                )
            except KeyError as error:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND, f"no prompt {key}"
                ) from error

    @router.post("/roles", response_model=None)
    async def add_role(  # pyright: ignore[reportUnusedFunction]
        body: NewRoleIn, request: Request, _: Session
    ) -> ConfigGroupOut | JSONResponse:
        services = _services(request)
        config_dir, root = _dirs(services)
        async with services.config_lock:
            try:
                await roles_admin.add_role(services, root, config_dir, body)
            except ConfigInvalid as error:
                return _invalid(error)
        return _group_out(config_dir, "roles")

    @router.delete("/roles/{role_id}", response_model=None)
    async def delete_role(  # pyright: ignore[reportUnusedFunction]
        role_id: str, request: Request, _: Session
    ) -> ConfigGroupOut | JSONResponse:
        services = _services(request)
        config_dir, root = _dirs(services)
        async with services.config_lock:
            try:
                await roles_admin.delete_role(services, root, config_dir, role_id)
            except roles_admin.RoleNotFoundError as error:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND, f"no role {role_id}"
                ) from error
            except ConfigInvalid as error:
                return _invalid(error)
        return _group_out(config_dir, "roles")

    @router.put("/{name}", response_model=None)
    async def save(  # pyright: ignore[reportUnusedFunction]
        name: str, body: ConfigSaveIn, request: Request, _: Session
    ) -> ConfigGroupOut | JSONResponse:
        _editable(name)
        services = _services(request)
        async with services.config_lock:
            return await save_group(
                services,
                name,
                body.values,
                None,
                confirm_loosening=body.confirm_loosening,
            )

    return router
