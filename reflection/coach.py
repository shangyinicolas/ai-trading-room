"""The coach's reflection: read the period, interview, decide, save once."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from core.clock import Clock
from core.settings import RiskSettings
from meeting.config import (
    MeetingConfig,
    ReflectionConfig,
    RoleKind,
    RolesConfig,
    coach_problem,
)
from meeting.costs import PricingConfig, cost_usd, usd_to_aud
from meeting.llm import LlmClient, LlmRequest, Usage
from meeting.prompts import ANALYST_TEMPLATE, read_role_prompt
from meeting.store import MeetingStore, NewProposal
from reflection.material import (
    Feedback,
    MaterialBroker,
    build_material,
    interview_excerpt,
    role_samples,
)
from reflection.rules import (
    MAX_LESSONS_PER_SYMBOL,
    Lesson,
    LessonPlan,
    check_proposal,
    current_prompt,
    expired,
    fingerprint,
    plan_lessons,
    plan_symbol_lessons,
    target_fingerprint,
)
from reflection.schemas import Findings, FollowUp, Mistake, ProposalIn, Verdict

logger = logging.getLogger(__name__)


class ReflectionUnavailable(Exception):
    """The configs have no usable coach; the message says why."""


class ReflectionBusy(Exception):
    """Another reflection is running."""


class Reflector:
    def __init__(
        self,
        *,
        store: MeetingStore,
        coach_llm: LlmClient,
        role_llm: LlmClient,
        broker: MaterialBroker | None,
        pricing: PricingConfig,
        clock: Clock,
        project_root: Path,
        roles: RolesConfig,
        meetings: MeetingConfig,
        risk: RiskSettings | None = None,
        on_done: Callable[[int], Awaitable[None]] | None = None,
    ) -> None:
        self._risk = risk
        self._on_done = on_done
        self._store = store
        self._coach_llm = coach_llm
        self._role_llm = role_llm
        self._broker = broker
        self._pricing = pricing
        self._clock = clock
        self._project_root = project_root
        self._roles = roles
        self._meetings = meetings
        self._tasks: set[asyncio.Task[None]] = set()

    def update_config(
        self,
        *,
        roles: RolesConfig,
        meetings: MeetingConfig,
        pricing: PricingConfig | None = None,
        risk: RiskSettings | None = None,
    ) -> None:
        """Configs saved on the settings page reach the next reflection."""
        self._roles = roles
        self._meetings = meetings
        if risk is not None:
            self._risk = risk
        if pricing is not None:
            self._pricing = pricing

    @property
    def config(self) -> ReflectionConfig:
        return self._meetings.reflection

    def problem(self) -> str | None:
        return coach_problem(self._meetings, self._roles)

    async def start(self, trigger: str, directive: str | None = None) -> int:
        """Start a reflection in the background and return its id.

        ``directive`` is what the user told the coach to look at (``@coach ...``);
        it starts the review at once and the coach takes it as the first task."""
        reason = self.problem()
        if reason is not None:
            raise ReflectionUnavailable(reason)
        reflection_id = await self._store.start_reflection(trigger, self._clock.now())
        if reflection_id is None:
            raise ReflectionBusy("a reflection is already running")
        task = asyncio.create_task(self.run(reflection_id, directive))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return reflection_id

    async def wait(self) -> None:
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def run(self, reflection_id: int, directive: str | None = None) -> None:
        roles, meetings = self._roles, self._meetings
        try:
            await self._reflect(reflection_id, roles, meetings, directive)
        except asyncio.CancelledError:
            await asyncio.shield(
                self._store.finish_reflection(
                    reflection_id,
                    status="failed",
                    at=self._clock.now(),
                    error="stopped: the backend is shutting down",
                )
            )
            raise
        except Exception as error:
            logger.exception("reflection %s failed", reflection_id)
            await self._store.finish_reflection(
                reflection_id,
                status="failed",
                at=self._clock.now(),
                error=f"{type(error).__name__}: {error}",
            )
        if directive and self._on_done is not None:
            try:
                await self._on_done(reflection_id)
            except Exception:
                logger.exception(
                    "telling the user about reflection %s failed", reflection_id
                )

    # --- the flow -----------------------------------------------------------------

    async def _reflect(
        self,
        reflection_id: int,
        roles: RolesConfig,
        meetings: MeetingConfig,
        directive: str | None = None,
    ) -> None:
        config = meetings.reflection
        now = self._clock.now()
        material = await build_material(
            self._store,
            self._broker,
            roles,
            since=now - timedelta(days=config.lookback_days),
            project_root=self._project_root,
            feedback_limit=(
                config.feedback_max_items if config.use_user_feedback else 0
            ),
            coach=config.coach,
            allow_empty=directive is not None,
            min_sample=config.lesson_min_sample,
            rebalance_min_delta=(
                self._risk.rebalance_min_delta_pct if self._risk is not None else None
            ),
        )
        if not material.meeting_ids and directive is None:
            await self._store.finish_reflection(
                reflection_id, status="no_material", at=self._clock.now()
            )
            return
        lessons = await self._store.active_lessons()
        symbol_lessons = await self._store.active_symbol_lesson_rows()
        call = _Calls(
            deps=_Deps(
                store=self._store,
                coach_llm=self._coach_llm,
                role_llm=self._role_llm,
                broker=self._broker,
                pricing=self._pricing,
                clock=self._clock,
                project_root=self._project_root,
            ),
            reflection_id=reflection_id,
            roles=roles,
            coach=config.coach,
            lessons=lessons,
            feedback=material.feedback,
        )
        focus = _focus_roles(directive, roles, config.coach)
        material_text = (
            material.text
            if material.meeting_ids
            else "No meeting finished in the review period." + "\n\n" + material.text
        )
        findings = await call.coach(
            Findings,
            [
                material_text,
                *_directive_msgs(directive, focus),
                "Review this period. Name the role mistakes worth an interview, "
                f"at most {config.max_interviews}, each with the meeting id from "
                "the material and one question for the role. "
                + _TRACK_RECORD_GUIDANCE
                + _feedback_line(material.feedback_roles),
            ],
        )
        interviews = [
            await call.interview(m) for m in findings.mistakes[: config.max_interviews]
        ]
        # The coach may rewrite only prompts it has read: those of the roles
        # it interviewed. A new analyst starts from the shared template.
        shown: dict[str, str] = {}
        for interview in interviews:
            role_id = str(interview["role_id"])
            prompt = current_prompt(self._project_root, roles, role_id)
            if prompt is not None and role_id != config.coach:
                shown[role_id] = prompt
        for role_id in focus:
            prompt = current_prompt(self._project_root, roles, role_id)
            if prompt is not None and role_id != config.coach:
                shown.setdefault(role_id, prompt)
        template = self._template()
        verdict = await call.coach(
            Verdict,
            [
                material_text,
                *_directive_msgs(directive, focus, deciding=True),
                "Your findings: " + findings.model_dump_json(),
                "Interviews: " + _interviews_text(interviews),
                _prompts_text(shown, template),
                "Now decide. Lessons: add, replace (with lesson_id), remove or "
                "confirm; at most "
                f"{config.max_lessons_per_role} per role, one sentence of at most "
                f"{config.lesson_max_chars} characters. "
                + _basis_line(config.lesson_min_sample)
                + "Symbol lessons "
                "(symbol_lessons) are facts about one stock that every role sees "
                f"when it is discussed: at most {MAX_LESSONS_PER_SYMBOL} per "
                "symbol, same sentence limit, same operations, and they expire "
                f"after {config.lesson_ttl_days} days unless you confirm them. "
                "Proposals: prompt, model, "
                "add_role or remove_role only, each with a reason; a prompt "
                "rewrite is only for a prompt shown above, is the full new text, "
                "keeps the 'Rules for every role:' block, and grows at most "
                f"{int(config.prompt_growth_limit * 100)}%; a new analyst's prompt "
                "follows the template the same way.",
            ],
        )
        known = frozenset(r.id for r in roles.roles if r.kind is RoleKind.LLM)
        plan = plan_lessons(
            lessons,
            verdict.lessons,
            known_roles=known,
            coach=config.coach,
            max_per_role=config.max_lessons_per_role,
            max_chars=config.lesson_max_chars,
            samples=await role_samples(self._store),
            min_sample=config.lesson_min_sample,
        )
        symbol_plan = plan_symbol_lessons(
            symbol_lessons, verdict.symbol_lessons, max_chars=config.lesson_max_chars
        )
        plan = LessonPlan(
            add=plan.add,
            symbol_add=symbol_plan.symbol_add,
            replace=[*plan.replace, *symbol_plan.replace],
            remove=[*plan.remove, *symbol_plan.remove],
            confirm=[*plan.confirm, *symbol_plan.confirm],
            notes=[*plan.notes, *symbol_plan.notes],
        )
        plan, held = _hold_for_approval(
            plan, lessons, frozenset(config.lessons_need_approval)
        )
        gone = {*plan.remove, *(old for old, _ in plan.replace)}
        # A lesson a held proposal would replace stays fresh while the user decides.
        waiting = [
            int(p.payload["replaces"])
            for p in held
            if p.payload.get("replaces") is not None
        ]
        plan = replace(plan, confirm=[*plan.confirm, *waiting])
        expire = [
            lesson_id
            for lesson_id in expired(
                [*lessons, *symbol_lessons],
                plan.confirm,
                now=now,
                ttl_days=config.lesson_ttl_days,
            )
            if lesson_id not in gone
        ]
        proposals = [
            *held,
            *(
                self._proposal(p, roles, meetings, shown, template)
                for p in verdict.proposals
            ),
        ]
        await self._store.finish_reflection(
            reflection_id,
            status="done",
            at=self._clock.now(),
            headline=verdict.headline,
            summary=verdict.summary,
            interviews=interviews,
            notes=plan.notes,
            plan=plan,
            expire=expire,
            proposals=proposals,
        )

    def _template(self) -> str:
        path = self._project_root / ANALYST_TEMPLATE
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def _proposal(
        self,
        p: ProposalIn,
        roles: RolesConfig,
        meetings: MeetingConfig,
        shown: dict[str, str],
        template: str,
    ) -> NewProposal:
        prompt = current_prompt(self._project_root, roles, p.role_id)
        reason = check_proposal(
            p,
            roles=roles,
            meeting=meetings,
            priced_models=self._pricing.models.keys(),
            current_prompt=template if p.kind == "add_role" else prompt,
            growth_limit=meetings.reflection.prompt_growth_limit,
        )
        if reason is None and p.kind == "prompt" and p.role_id not in shown:
            reason = (
                f"the coach did not see the prompt of {p.role_id}; only the "
                "prompts of interviewed roles can be rewritten"
            )
        payload = p.model_dump(exclude={"kind", "role_id", "reason"}, exclude_none=True)
        return NewProposal(
            kind=p.kind,
            role_id=p.role_id,
            payload=payload,
            reason=p.reason,
            base_fingerprint=target_fingerprint(p.kind, p.role_id, roles, prompt),
            status="pending" if reason is None else "failed",
            result=reason,
        )


_APPROVAL_REASON = (
    "A lesson for {role} changes how it rates, holds or sizes positions, "
    "so it waits for your approval."
)


def _hold_for_approval(
    plan: LessonPlan,
    lessons: list[Lesson],
    roles: frozenset[str],
) -> tuple[LessonPlan, list[NewProposal]]:
    """Move new and replacing lessons of ``roles`` out of the plan into
    ``lesson`` proposals the user accepts or rejects."""
    owner = {lesson.lesson_id: lesson for lesson in lessons}
    held: list[NewProposal] = []

    def propose(role_id: str, text: str, replaces: Lesson | None) -> None:
        payload: dict[str, Any] = {"text": text, "replaces": None}
        if replaces is not None:
            payload["replaces"] = replaces.lesson_id
            payload["replaced_text"] = replaces.text
        held.append(
            NewProposal(
                kind="lesson",
                role_id=role_id,
                payload=payload,
                reason=_APPROVAL_REASON.format(role=role_id),
                base_fingerprint=fingerprint(
                    f"lesson:{replaces.lesson_id if replaces else ''}"
                ),
            )
        )

    add: list[tuple[str, str]] = []
    for role_id, text in plan.add:
        if role_id in roles:
            propose(role_id, text, None)
        else:
            add.append((role_id, text))
    replace: list[tuple[int, str]] = []
    for old_id, text in plan.replace:
        old = owner.get(old_id)
        if old is not None and old.role_id in roles:
            propose(old.role_id, text, old)
        else:
            replace.append((old_id, text))
    kept = LessonPlan(
        add=add,
        symbol_add=plan.symbol_add,
        replace=replace,
        remove=plan.remove,
        confirm=plan.confirm,
        notes=plan.notes,
    )
    return kept, held


def _focus_roles(directive: str | None, roles: RolesConfig, coach: str) -> list[str]:
    """The LLM roles the user's request names, by id or display name."""
    if not directive:
        return []
    text = directive.lower()
    return [
        role.id
        for role in roles.roles
        if role.kind is RoleKind.LLM
        and role.id != coach
        and (role.id.lower() in text or role.display_name.lower() in text)
    ]


def _directive_line(
    directive: str | None, focus: list[str], *, deciding: bool = False
) -> str:
    """The user's own request to the coach, first in line; empty when none."""
    if not directive:
        return ""
    named = f" It names: {', '.join(focus)}." if focus else ""
    if deciding:
        return (
            f"The user asked you directly: {directive!r}.{named} Settle that first. "
            "A lesson takes effect at the next meeting; changing a prompt or a "
            "model is a proposal the user approves."
        )
    return (
        f"The user asked you directly: {directive!r}.{named} Treat it as your "
        "first task and start now: interview the role it concerns before "
        "anything else, using the meeting that shows the problem best. The "
        "user's words are a request to look into it, not proof; check the facts "
        "and the role's answer before you decide. "
    )


def _directive_msgs(
    directive: str | None, focus: list[str], *, deciding: bool = False
) -> list[str]:
    line = _directive_line(directive, focus, deciding=deciding)
    return [line] if line else []


_TRACK_RECORD_GUIDANCE = (
    "The material ends with the track record: each call's absolute move and its "
    "move against SPY (index ETFs are judged on their own move). Prefer calls "
    "that turned out wrong, but a call's signal number is made by code from the "
    "role's label and the count of its bullish and bearish points; it is not the "
    "role's own confidence, so never call a role overconfident because of it. "
    "The meeting id you name must be one from this period's material, even "
    "though the track record also lists older calls. Small samples are not "
    "conclusions: do not blame a role for a handful of misses. Position changes "
    "are what the orders and fills show, never the decisions' target weights. "
    "Each question must be open and neutral: ask what the role saw and why it "
    "decided as it did, or ask about one fact; never suggest the answer (no "
    "'was this overconfident?' or 'did you consider X?'). "
)

_OPEN_QUESTION = (
    "Before anything else: in your own words, what did you see in this "
    "meeting, and why did you decide as you did at the time?"
)

_INTERVIEW_INTRO = (
    "The coach is reviewing your work in this meeting. Explain your reasoning "
    "as it was at the time. You may disagree with the coach: if the evidence you "
    "had supported your call, defend it; agreeing to be polite helps no one. "
    "Facts under 'After the fact' were not available to you when you decided. "
    "Answer briefly."
)


def _basis_line(min_sample: int) -> str:
    gate = (
        f"An outcome lesson for a role with fewer than {min_sample} scored 1-day "
        "calls in the track record is dropped. "
        if min_sample > 0
        else ""
    )
    return (
        "Give each added or replaced lesson a basis: 'process' only for a "
        "mistake visible in the record without knowing what the price did later "
        "(misread data, contradicted itself, broke its own stated rule, used a "
        "fact wrongly); otherwise 'outcome'. " + gate
    )


def _feedback_line(roles: tuple[str, ...]) -> str:
    """Point the coach at the roles the user pushed back on, or nothing."""
    if not roles:
        return ""
    return (
        "The user pushed back on these roles with @ messages (see User feedback): "
        + ", ".join(roles)
        + ". Interview them first, using what the user said as your lead; the "
        "user can be wrong, so check the facts before blaming the role. "
    )


def _prompts_text(shown: dict[str, str], template: str) -> str:
    parts = ["Prompts you may rewrite (only these):"]
    if not shown:
        parts.append("none")
    for role_id, prompt in shown.items():
        parts.append(f"### {role_id} ({len(prompt)} characters)\n{prompt}")
    parts.append(f"### Template for a new analyst ({len(template)} characters)")
    parts.append(template)
    return "\n".join(parts)


def _interviews_text(interviews: list[dict[str, Any]]) -> str:
    if not interviews:
        return "none"
    parts: list[str] = []
    for interview in interviews:
        turns = "\n".join(f"  {t['speaker']}: {t['text']}" for t in interview["turns"])
        error = (
            f"\n  (interview not finished: {interview['error']})"
            if interview.get("error")
            else ""
        )
        parts.append(
            f"{interview['role_id']} on {interview['meeting_id']}:\n{turns}{error}"
        )
    return "\n".join(parts)


@dataclass(frozen=True)
class _Deps:
    store: MeetingStore
    coach_llm: LlmClient
    role_llm: LlmClient
    broker: MaterialBroker | None
    pricing: PricingConfig
    clock: Clock
    project_root: Path


class _Calls:
    """The calls of one reflection, each recorded as LLM usage."""

    def __init__(
        self,
        *,
        deps: _Deps,
        reflection_id: int,
        roles: RolesConfig,
        coach: str,
        lessons: list[Lesson],
        feedback: tuple[Feedback, ...] = (),
    ) -> None:
        self._r = deps
        self._feedback = feedback
        self._meeting_id = f"reflection:{reflection_id}"
        self._roles = roles
        self._coach = coach
        self._lessons = lessons

    def _system(self, role_id: str) -> str:
        texts = [lesson.text for lesson in self._lessons if lesson.role_id == role_id]
        return read_role_prompt(self._r.project_root, self._roles, role_id, texts)

    async def _record(self, role_id: str, usage: Usage) -> None:
        r = self._r
        usd = cost_usd(usage, r.pricing)
        await r.store.record_llm_usage(
            meeting_id=self._meeting_id,
            role_id=role_id,
            model=usage.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cost_usd=usd,
            cost_aud=usd_to_aud(usd, r.pricing),
            at=r.clock.now(),
        )

    async def coach[T: BaseModel](self, schema: type[T], messages: list[str]) -> T:
        model = self._roles.get(self._coach).model
        assert model is not None
        request = LlmRequest(
            role_id=self._coach,
            model=model,
            system=self._system(self._coach),
            messages=messages,
        )
        answer, usage = await self._r.coach_llm.structured(request, schema)
        await self._record(self._coach, usage)
        return answer

    async def _speak(self, role_id: str, model: str, messages: list[str]) -> str:
        request = LlmRequest(
            role_id=role_id,
            model=model,
            system=self._system(role_id),
            messages=messages,
        )
        text, usage = await self._r.role_llm.speak(request)
        await self._record(role_id, usage)
        return text

    async def interview(self, mistake: Mistake) -> dict[str, Any]:
        record: dict[str, Any] = {
            "role_id": mistake.role_id,
            "meeting_id": mistake.meeting_id,
            "what": mistake.what,
            "turns": [],
            "error": None,
        }
        roles = self._roles
        if (
            mistake.role_id == self._coach
            or mistake.role_id not in roles.ids()
            or roles.get(mistake.role_id).kind is not RoleKind.LLM
        ):
            record["error"] = f"{mistake.role_id} is not a role the coach can interview"
            return record
        model = roles.get(mistake.role_id).model
        assert model is not None
        turns: list[dict[str, str]] = record["turns"]
        try:
            excerpt = await interview_excerpt(
                self._r.store,
                mistake.meeting_id,
                mistake.role_id,
                self._r.broker,
                self._feedback,
            )
            intro = _INTERVIEW_INTRO
            opening = _OPEN_QUESTION
            turns.append({"speaker": self._coach, "text": opening})
            answer = await self._speak(
                mistake.role_id, model, [excerpt, intro, f"Coach: {opening}"]
            )
            turns.append({"speaker": mistake.role_id, "text": answer})
            turns.append({"speaker": self._coach, "text": mistake.question})
            answer = await self._speak(
                mistake.role_id, model, [excerpt, intro, _interviews_text([record])]
            )
            turns.append({"speaker": mistake.role_id, "text": answer})
            follow = await self.coach(
                FollowUp,
                [
                    f"Interview with {mistake.role_id} about: {mistake.what}",
                    _interviews_text([record]),
                    "Ask one follow-up question only if the cause is still unclear; "
                    "otherwise leave question empty.",
                ],
            )
            if follow.question:
                turns.append({"speaker": self._coach, "text": follow.question})
                answer = await self._speak(
                    mistake.role_id,
                    model,
                    [excerpt, intro, _interviews_text([record])],
                )
                turns.append({"speaker": mistake.role_id, "text": answer})
        except Exception as error:
            logger.warning("interview of %s failed: %s", mistake.role_id, error)
            record["error"] = f"{type(error).__name__}: {error}"
        return record
