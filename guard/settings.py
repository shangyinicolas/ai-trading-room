"""Guard process settings (config/local/guard.yaml)."""

from decimal import Decimal
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class GuardSettings(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )

    tick_s: Annotated[float, Field(ge=0.5, le=3600)] = 5.0
    """Seconds between guard checks."""
    sell_offset_pct: Annotated[Decimal, Field(ge=0, lt=Decimal("0.05"))] = Decimal(
        "0.005"
    )
    """Guard sell limit is the quote times (1 - this); must stay within the risk
    limit price deviation."""
    stop_atr: Annotated[Decimal, Field(gt=0, le=20)] = Decimal(2)
    """Stop loss at entry minus this many ATR(14)."""
    take_atr: Annotated[Decimal, Field(gt=0, le=50)] = Decimal(3)
    """Take profit at entry plus this many ATR(14)."""
    inverse_max_days: Annotated[int, Field(ge=1, le=60)] = 5
    """Inverse ETFs are closed after this many trading days."""
    account_alert_drawdown_pct: Annotated[Decimal, Field(gt=0, lt=1)] = Decimal("0.20")
    """Push a notice once a day while the whole account, core ETF included, is
    this far below its highest value. It only tells you; it sells nothing."""
    alert_after_s: Annotated[float, Field(gt=0, le=86400)] = 60.0
    """Push an alert once the broker gateway has been unreachable this many seconds."""
    retry_after_s: Annotated[float, Field(gt=0, le=86400)] = 60.0
    """Wait before re-sending a guard sell that was rejected or cancelled."""
    max_attempts: Annotated[int, Field(ge=1, le=20)] = 3
    """Guard sells per reason, symbol and day."""
    broker_readonly_url: str = Field(min_length=1)
    """Address of the read-only broker gateway."""
    broker_trading_url: str = Field(min_length=1)
    """Address of the trading broker gateway."""
    data_dir: Path = Path("data")
    """Where guard.db lives, relative to the project root."""
