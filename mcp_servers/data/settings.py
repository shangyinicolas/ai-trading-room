"""Data source settings (config/local/data.yaml)."""

from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class DataSettings(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )

    moomoo_enabled: bool
    """Use moomoo OpenD for quotes first; yfinance answers when it cannot."""
    moomoo_host: str = Field(min_length=1)
    """OpenD host (file-only)."""
    moomoo_port: Annotated[int, Field(ge=1, le=65535)]
    """OpenD port (file-only)."""
    yfinance_enabled: bool
    """Use yfinance (Yahoo) as the fallback quote and fundamentals source."""
    breadth_detail_url: str = Field(min_length=1)
    """Market breadth detail file (a fixed fetch target, file-only)."""
    breadth_summary_url: str = Field(min_length=1)
    """Market breadth summary file (a fixed fetch target, file-only)."""
    cache_dir: Path
    """Relative to the project root; git-ignored (third-party data)."""
    request_timeout_s: Annotated[float, Field(gt=0, le=300)]
    """Longest wait for one data request."""
    max_news_items: Annotated[int, Field(ge=1, le=100)] = 20
    """Most headlines one news request may return, whatever the caller asks."""
    max_bars: Annotated[int, Field(ge=1, le=1000)] = 250
    """Most daily bars one bars request may return."""
    indicator_history_days: Annotated[int, Field(ge=200, le=1000)] = 250
    """Daily bars read to compute the indicators; the 200-day average needs 200."""
    moomoo_cool_down_s: Annotated[float, Field(ge=1, le=3600)] = 60.0
    """After a moomoo timeout its calls are skipped for this long."""
    breadth_max_stale_trading_days: Annotated[int, Field(ge=1, le=30)] = 5
    """Breadth data older than this many trading days is reported as stale."""
    broker_readonly_url: str = Field(min_length=1)
    """The broker gateway's read-only MCP endpoint, for the risk-status server."""
