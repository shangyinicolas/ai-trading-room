"""Backend process settings (config/local/backend.yaml)."""

from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

_LOOPBACK = "127.0.0.1"
_LOCAL_NAMES = frozenset({"127.0.0.1", "localhost"})


class BackendSettings(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )

    host: str = Field(min_length=1)
    """The address the backend listens on; always loopback (file-only). A
    container overrides it with AI_TRADER_BIND_HOST, never the file."""
    port: Annotated[int, Field(ge=1024, le=65535)]
    """The port of the web page. Changing it moves the page: a container must
    publish the same port and a Tailscale forward must follow."""
    data_dir: Path
    """meetings.db and checkpoints.db live here; relative to the project root."""
    broker_readonly_url: str = Field(min_length=1)
    """Address of the read-only broker gateway (file-only)."""
    broker_trading_url: str = Field(min_length=1)
    """Address of the trading broker gateway (file-only)."""
    llm: Literal["fake", "anthropic", "real"]
    """fake for free runs; real (or the older name anthropic) calls each role's
    model at its provider, as pricing.yaml says."""
    allow_manual_meetings: bool
    """Lets the web page start meetings by hand (demos, before the scheduler)."""
    allowed_hosts: Annotated[
        tuple[Annotated[str, Field(min_length=1, max_length=253)], ...],
        Field(min_length=1),
    ] = ("127.0.0.1", "localhost")
    """Host names the page may be opened under, e.g. the Tailscale name. It must
    keep 127.0.0.1 or localhost so the page stays reachable from this machine."""

    @model_validator(mode="after")
    def _check_host(self) -> Self:
        # The page is reached through Tailscale,
        # which forwards to loopback; never listen on a public interface.
        if self.host != _LOOPBACK:
            raise ValueError(f"host must be {_LOOPBACK}")
        if any("*" in host for host in self.allowed_hosts):
            # A wildcard would accept any name the page is reached
            # under, including a public one.
            raise ValueError("allowed_hosts must name each host; '*' is refused")
        if not _LOCAL_NAMES & set(self.allowed_hosts):
            # A save that dropped both would lock the owner out of the page.
            raise ValueError("allowed_hosts must keep 127.0.0.1 or localhost")
        return self
