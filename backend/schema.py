"""Export the JSON Schema of everything the web page sends or receives.

``uv run python -m backend.schema`` writes web/src/api/schema.json; the page's
TypeScript types are generated from it (``npm run gen:types``), so the backend
models stay the one definition.
"""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from backend.api import (
    AskIn,
    AskOut,
    MeetingDetailOut,
    MeetingOut,
    RolesOut,
    StartMeetingIn,
    StartMeetingOut,
    SummaryOut,
)
from backend.attendance import AttendanceOut, KindAttendanceOut, PinsIn
from backend.config_admin.api import (
    ConfigErrorsOut,
    ConfigOverviewOut,
    ConfigSaveIn,
    ConfigVersionOut,
    LooseningOut,
    PromptIn,
    RollbackIn,
)
from backend.config_admin.prompts import PromptOut
from backend.costs import CostsOut
from backend.news import AlertListOut, BriefingOut, NewsListOut, SourcesOut
from backend.portfolio import PortfolioOut
from backend.protocol import ClientMessage, ServerMessage
from backend.reflection import ProposalOut, ReflectionsOut, StartedReflectionOut
from backend.schedule import ScheduleTodayOut
from backend.strategies import StrategiesOut
from backend.track_record import TrackRecordOut
from backend.watchlist import WatchlistOut
from meeting.events import Event

WEB_SRC = Path(__file__).resolve().parents[1] / "web" / "src"
SCHEMA_PATH = WEB_SRC / "api" / "schema.json"


class WebApi(BaseModel):
    """Not sent anywhere: a root that names every type the page uses."""

    server_message: ServerMessage
    client_message: ClientMessage
    event: Event
    meeting: MeetingOut
    meeting_detail: MeetingDetailOut
    roles: RolesOut
    summary: SummaryOut
    start_meeting: StartMeetingIn
    started_meeting: StartMeetingOut
    ask: AskIn
    answer: AskOut
    watchlist: WatchlistOut
    config: ConfigOverviewOut
    save_config: ConfigSaveIn
    config_errors: ConfigErrorsOut
    loosening: LooseningOut
    config_version: ConfigVersionOut
    rollback: RollbackIn
    prompt: PromptOut
    save_prompt: PromptIn
    attendance: AttendanceOut
    kind_attendance: KindAttendanceOut
    reflections: ReflectionsOut
    started_reflection: StartedReflectionOut
    proposal: ProposalOut
    save_pins: PinsIn
    schedule_today: ScheduleTodayOut
    news: NewsListOut
    news_alerts: AlertListOut
    news_sources: SourcesOut
    news_briefing: BriefingOut
    track_record: TrackRecordOut
    strategies: StrategiesOut
    costs: CostsOut
    portfolio: PortfolioOut


def build_schema() -> dict[str, Any]:
    return WebApi.model_json_schema(mode="serialization")


def render_schema() -> str:
    return json.dumps(build_schema(), indent=2, sort_keys=True) + "\n"


def main() -> None:
    SCHEMA_PATH.parent.mkdir(parents=True, exist_ok=True)
    SCHEMA_PATH.write_text(render_schema(), encoding="utf-8", newline="\n")
    print(f"wrote {SCHEMA_PATH}")


if __name__ == "__main__":
    main()
