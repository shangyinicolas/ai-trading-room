"""``@coach`` messages and proposal decisions, shared by the web page and Telegram.

Both entrances call the same two functions, so the phone and the Growth page
cannot disagree: a message that names the coach starts a reflection now, and a
proposal is approved or rejected by the same code, first decision wins.
"""

import logging

from backend.services import AppServices, budget_refusal
from reflection.apply import (
    ProposalNotPending,
    StaleProposal,
    accept,
    reject,
)
from reflection.directed import Outcome, coach_directive, request_reflection

logger = logging.getLogger(__name__)


async def coach_request(services: AppServices, text: str) -> Outcome | None:
    """Start a reflection when ``text`` names the coach; None when it does not."""
    reflector = services.reflector
    if reflector is None:
        # Nothing to ask; the coach is not set up. A message that names a role
        # that does not exist is not for the coach either.
        return None
    directive = coach_directive(text, services.roles, reflector.config.coach)
    if directive is None:
        return None
    return await request_reflection(
        reflector, directive, refusal=lambda: budget_refusal(services)
    )


async def decide_proposal(
    services: AppServices, proposal_id: int, accepting: bool
) -> str:
    """Approve or reject; returns the text key to tell the user."""
    try:
        if accepting:
            record = await accept(services, proposal_id)
        else:
            record = await reject(services, proposal_id)
    except LookupError:
        return "decided"
    except ProposalNotPending:
        return "decided"
    except StaleProposal:
        return "stale_proposal"
    except Exception:
        logger.exception("proposal %s decision failed", proposal_id)
        return "not_applied"
    if accepting and record.status != "accepted":
        return "not_applied"
    return "approved" if accepting else "rejected"
