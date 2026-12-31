"""Tell the user how a reflection they asked for with ``@coach`` ended.

One summary push, then one message per proposal that waits for approval. With
Telegram replies on, each of those carries an approve and a reject button; the
buttons run the same code as the Growth page, and whichever comes first wins.
Nothing here raises: a failed push is logged and the reflection stays on the
Growth page.
"""

import difflib
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from meeting.config import RolesConfig
from meeting.store import MeetingStore, ProposalRecord, ReflectionRecord
from notify.models import Notice, RichMessage
from notify.render import (
    clip,
    render_proposal,
    render_reflection_done,
    render_reflection_failed,
    tg_text,
)
from notify.settings import NotifyPrefs
from reflection.rules import current_prompt

logger = logging.getLogger(__name__)

DIFF_LIMIT = 1200
"""Longest changed-lines excerpt in a prompt proposal message."""


class Sender(Protocol):
    async def send(self, notice: Notice | RichMessage) -> bool: ...


class ButtonSender(Protocol):
    async def send_text(
        self,
        text: str,
        *,
        reply_to: int | None = None,
        buttons: list[tuple[str, str]] | None = None,
    ) -> int | None: ...


def _diff(old: str, new: str) -> str:
    lines = [
        line
        for line in difflib.unified_diff(
            old.splitlines(), new.splitlines(), lineterm="", n=0
        )
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]
    return clip("\n".join(lines), DIFF_LIMIT)


def proposal_text(
    proposal: ProposalRecord, roles: RolesConfig, root: Path
) -> str | None:
    """The proposal in plain words, None for a kind this does not know."""
    payload = proposal.payload
    reason = clip(proposal.reason, 300)
    role = proposal.role_id
    if proposal.kind == "prompt":
        old = current_prompt(root, roles, role) or ""
        new = str(payload.get("prompt_text", ""))
        return render_proposal(
            "prompt",
            role=role,
            reason=reason,
            old=str(len(old)),
            new=str(len(new)),
            diff=_diff(old, new),
        )
    if proposal.kind == "model":
        old_model = roles.get(role).model if role in roles.ids() else "?"
        return render_proposal(
            "model",
            role=role,
            old=str(old_model),
            new=str(payload.get("model", "?")),
            reason=reason,
        )
    if proposal.kind == "add_role":
        return render_proposal(
            "add_role",
            role=role,
            name=str(payload.get("display_name", role)),
            desc=clip(str(payload.get("description", "")), 200),
            model=str(payload.get("model", "")),
            reason=reason,
        )
    if proposal.kind == "remove_role":
        return render_proposal("remove_role", role=role, reason=reason)
    if proposal.kind == "lesson":
        return render_proposal(
            "lesson",
            role=role,
            text=clip(str(payload.get("text", "")), 300),
            reason=reason,
        )
    return None


class ReflectionPusher:
    def __init__(
        self,
        *,
        store: MeetingStore,
        notifier: Sender,
        api: ButtonSender | None,
        prefs: NotifyPrefs,
        roles: Callable[[], RolesConfig],
        project_root: Path,
    ) -> None:
        self._store = store
        self._notifier = notifier
        self._api = api
        self._prefs = prefs
        self._roles = roles
        self._root = project_root

    async def done(self, reflection_id: int) -> None:
        try:
            await self._done(reflection_id)
        except Exception:
            logger.exception("reflection %s push failed", reflection_id)

    async def _find(self, reflection_id: int) -> ReflectionRecord | None:
        for record in await self._store.reflections(20):
            if record.reflection_id == reflection_id:
                return record
        return None

    async def _done(self, reflection_id: int) -> None:
        record = await self._find(reflection_id)
        if record is None:
            return
        if record.status != "done":
            await self._notifier.send(render_reflection_failed())
            return
        pending = [p for p in record.proposals if p.status == "pending"]
        buttons = self._api is not None and self._prefs.telegram.inbound.enabled
        message = render_reflection_done(
            headline=record.headline or "",
            summary=record.summary or "",
            lesson_changes=len(record.lesson_changes),
            pending=len(pending),
            buttons=buttons,
        )
        await self._notifier.send(message)
        if not buttons or self._api is None:
            return
        roles = self._roles()
        yes = tg_text("approve_yes")
        no = tg_text("approve_no")
        for proposal in pending:
            text = proposal_text(proposal, roles, self._root)
            if text is None:
                continue
            try:
                await self._api.send_text(
                    text,
                    buttons=[
                        (yes, f"p|{proposal.proposal_id}|y"),
                        (no, f"p|{proposal.proposal_id}|n"),
                    ],
                )
            except Exception as error:
                logger.warning(
                    "proposal %s push failed: %s",
                    proposal.proposal_id,
                    type(error).__name__,
                )
