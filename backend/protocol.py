"""WebSocket messages between the page and the backend.

The page's TypeScript types are generated from these models, so the two sides
share one definition.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from meeting.events import Event

# --- page to backend ---------------------------------------------------------------


class SendMessage(BaseModel):
    """The user's message; with no meeting id it is a question for the Manager."""

    type: Literal["message"]
    meeting_id: str | None
    text: Annotated[str, Field(min_length=1, max_length=4000)]


class CatchUp(BaseModel):
    """Ask for every event of a meeting after ``after_seq`` (reconnects)."""

    type: Literal["catch_up"]
    meeting_id: str
    after_seq: Annotated[int, Field(ge=0)]


class ConfirmChange(BaseModel):
    """The user's Confirm or Dismiss on a change that adds risk."""

    type: Literal["confirm_change"]
    meeting_id: str
    source_seq: Annotated[int, Field(ge=0)]
    """Sequence number of the message the change came from."""
    accept: bool


ClientMessage = Annotated[
    SendMessage | CatchUp | ConfirmChange, Field(discriminator="type")
]
CLIENT_MESSAGE = TypeAdapter[SendMessage | CatchUp | ConfirmChange](ClientMessage)

# --- backend to page ---------------------------------------------------------------


class _Outgoing(BaseModel):
    # Fields with defaults (such as ``type``) are always sent, so the generated
    # TypeScript must mark them required for the page to narrow on ``type``.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class RunningMeeting(_Outgoing):
    meeting_id: str
    last_seq: int


class Snapshot(_Outgoing):
    type: Literal["snapshot"] = "snapshot"
    running: list[RunningMeeting]


class EventMessage(_Outgoing):
    type: Literal["event"] = "event"
    event: Event


class CatchUpReply(_Outgoing):
    type: Literal["catch_up"] = "catch_up"
    meeting_id: str
    events: list[Event]


class ManagerAnswer(_Outgoing):
    type: Literal["manager_answer"] = "manager_answer"
    answer: str


class ErrorMessage(_Outgoing):
    type: Literal["error"] = "error"
    message: str


ServerMessage = Annotated[
    Snapshot | EventMessage | CatchUpReply | ManagerAnswer | ErrorMessage,
    Field(discriminator="type"),
]
