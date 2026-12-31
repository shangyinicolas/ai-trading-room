"""Run the real backend in-process on a free port, over the meeting harness."""

import asyncio
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI

from backend.app import create_app, server_config
from backend.config_admin.live import LiveConfig
from backend.scheduler_control import SchedulerControl, SchedulerLoop
from backend.services import AppServices
from backend.watchlist import ListService
from core.secrets import Secrets
from meeting.fake_llm import FakeLlm
from meeting.runner import MeetingRunner
from reflection.coach import Reflector
from scheduler.settings import SchedulerSettings
from tests.meeting.harness import Harness, fake_llm, meeting_harness
from tests.meeting.test_runner import runner_for
from tests.universe.test_seed import Data

PASSWORD = "correct horse battery staple"


def make_secrets() -> Secrets:
    return Secrets.model_validate(
        {
            "AI_TRADER_WEB_PASSWORD": PASSWORD,
            "AI_TRADER_SESSION_SECRET": "x" * 40,
        }
    )


@dataclass
class Backend:
    url: str
    meeting: Harness
    runner: MeetingRunner
    llm: FakeLlm
    app: FastAPI
    services: AppServices
    config_dir: Path
    """A copy of config/: examples, plus local copies of the files the backend
    needs (risk, meeting, roles, guard; no scheduler)."""
    project_root: Path
    """Holds copies of prompts/ and skills/ for the roles page."""

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.url)

    async def logged_in(self) -> httpx.AsyncClient:
        client = self.client()
        response = await client.post("/api/login", json={"password": PASSWORD})
        response.raise_for_status()
        return client

    @property
    def ws_url(self) -> str:
        return self.url.replace("http://", "ws://") + "/ws"


REPO_ROOT = Path(__file__).resolve().parents[2]


def _config_copy(tmp_path: Path) -> tuple[Path, Path]:
    config_dir = tmp_path / "config"
    (config_dir / "local").mkdir(parents=True)
    for example in (REPO_ROOT / "config").glob("*.example.yaml"):
        shutil.copy(example, config_dir / example.name)
    for name in ("risk", "meeting", "roles", "guard"):
        shutil.copy(
            REPO_ROOT / "config" / f"{name}.example.yaml",
            config_dir / "local" / f"{name}.yaml",
        )
    root = tmp_path / "root"
    shutil.copytree(REPO_ROOT / "prompts", root / "prompts")
    shutil.copytree(REPO_ROOT / "skills", root / "skills")
    return config_dir, root


def _no_scheduler(_: SchedulerSettings) -> SchedulerLoop:
    raise RuntimeError("the test backend has no scheduler loop")


@asynccontextmanager
async def running_backend(
    tmp_path: Path,
    *,
    llm: FakeLlm | None = None,
    allow_manual_meetings: bool = True,
) -> AsyncIterator[Backend]:
    """Open inside the test body (MCP clients cannot live in async fixtures)."""
    async with meeting_harness(tmp_path) as h:
        fake = llm or fake_llm()
        runner = runner_for(h, fake)
        lists = ListService(
            store=h.store,
            universe=h.universe,
            market=Data(),
            readonly=h.readonly,
            clock=h.clock,
            scheduler_on=False,
        )
        services = AppServices(
            lists=lists,
            store=h.store,
            events=h.events,
            runner=runner,
            roles=h.roles,
            meetings=h.meetings,
            readonly=h.readonly,
            allow_manual_meetings=allow_manual_meetings,
        )
        config_dir, project_root = _config_copy(tmp_path)
        services.config_dir = config_dir
        services.project_root = project_root
        services.scheduler = SchedulerControl(_no_scheduler)
        services.reflector = Reflector(
            store=h.store,
            coach_llm=fake,
            role_llm=fake,
            broker=h.readonly,
            pricing=h.pricing,
            clock=h.clock,
            project_root=project_root,
            roles=h.roles,
            meetings=h.meetings,
        )
        services.live = LiveConfig(config_dir, runner, services.scheduler, services)
        app = create_app(services, make_secrets())
        server = uvicorn.Server(server_config(app, "127.0.0.1", 0))
        serving = asyncio.create_task(server.serve())
        # uvicorn exposes no startup event; poll its flag briefly.
        while not server.started:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        try:
            yield Backend(
                url=f"http://127.0.0.1:{port}",
                meeting=h,
                runner=runner,
                llm=fake,
                app=app,
                services=services,
                config_dir=config_dir,
                project_root=project_root,
            )
        finally:
            server.should_exit = True
            await serving
            await services.reflector.close()
            await runner.close()
