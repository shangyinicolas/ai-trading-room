"""Validated configuration models and the YAML loader.

Numbers are written as strings in YAML so they reach Decimal without passing
through float. Personal values live in config/local/ (git-ignored); the example
files hold fictional values.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)

from core.domain import AssetClass
from core.dynamic_pool import DynamicEntry, load_dynamic


def _reject_float(value: object) -> object:
    if isinstance(value, float):
        raise ValueError("write numbers as strings, not floats")
    return value


StrictDecimal = Annotated[Decimal, BeforeValidator(_reject_float)]
Fraction = Annotated[StrictDecimal, Field(gt=0, lt=1)]
PositiveDecimal = Annotated[StrictDecimal, Field(gt=0)]
Symbol = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9.]*$")]


class _Settings(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )


class RiskSettings(_Settings):
    """Hard-risk and sizing parameters; fractions are stored as 0.02 for 2%."""

    daily_loss_halt_pct: Fraction
    """Stop opening new positions for the rest of the day at this loss from the
    day start."""
    max_drawdown_halt_pct: Fraction
    """Halt all buying at this drawdown from the highest equity, gains and losses
    of the core ETF left out; needs a manual reset."""
    stock_max_weight_pct: Fraction
    """Largest weight of one stock, as a fraction of equity."""
    etf_max_weight_pct: Fraction
    """Largest weight of one ETF."""
    stocks_total_max_pct: Annotated[StrictDecimal, Field(gt=0, le=1)] = Decimal(1)
    """Largest combined weight of everything but the core ETF and inverse ETFs;
    1 means no limit of its own."""
    inverse_etf_max_weight_pct: Fraction
    """Largest weight of one 1x inverse ETF."""
    inverse_etf_total_max_pct: Fraction
    """Largest combined weight of all inverse ETFs."""
    cash_hard_floor_pct: Fraction
    """Cash that is never spent."""
    cash_reserve_pct: Fraction
    """Extra cash that only Buy-rated openings may spend."""
    max_positions: Annotated[int, Field(ge=1, le=100)]
    """Most positions held at once, inverse ETFs included, the core ETF not."""
    max_opening_orders_per_day: Annotated[int, Field(ge=1, le=100)]
    """Most opening (buy) orders per New York trading day."""
    limit_price_max_deviation_pct: Fraction
    """Largest gap between a limit price and the latest quote."""
    quote_max_age_s: Annotated[int, Field(ge=1, le=3600)]
    """Quotes older than this many seconds are rejected."""
    earnings_blackout_trading_days: Annotated[int, Field(ge=0, le=30)]
    """No new position in a stock this many trading days before its earnings."""
    stop_out_cooldown_trading_days: Annotated[int, Field(ge=0, le=60)]
    """No new position in a symbol for this many trading days after a stop-out."""
    rebalance_min_delta_pct: Fraction
    """Skip rebalancing trades smaller than this fraction of equity."""
    stop_loss_atr_multiple: Annotated[PositiveDecimal, Field(le=20)]
    """Stop loss at entry minus this many ATR(14)."""
    take_profit_atr_multiple: Annotated[PositiveDecimal, Field(le=50)]
    """Take profit at entry plus this many ATR(14)."""
    inverse_etf_max_holding_trading_days: Annotated[int, Field(ge=1, le=60)]
    """Close inverse ETFs after holding them this many trading days."""


class EtfInfo(_Settings):
    group: Literal["index", "sector", "haven"]
    """index, sector or haven; sector ETFs are what stocks belong to."""
    name: str | None = Field(default=None, max_length=80)
    """A display name for the page."""


class StockInfo(_Settings):
    sector: Symbol
    """The sector ETF this stock belongs to."""


class SeedSettings(_Settings):
    """Rules for generating the consideration list."""

    always: tuple[Symbol, ...] = ("SPY", "QQQ")
    """Symbols that are always on the list."""
    top_sectors: Annotated[int, Field(ge=1, le=11)] = 3
    """How many of the strongest sector ETFs go on the list."""
    havens_below_breadth: Annotated[float, Field(ge=0, le=100)] = 40
    """Haven ETFs are added when market breadth is below this score."""
    stocks_per_sector: Annotated[int, Field(ge=0, le=10)] = 3
    """Most stocks taken from each chosen sector."""
    max_stocks: Annotated[int, Field(ge=0, le=30)] = 8
    """Most stocks on the list in total."""
    trend_sma_days: Annotated[int, Field(ge=2, le=400)] = 50
    """Moving-average length of the trend test."""
    return_days: Annotated[int, Field(ge=1, le=250)] = 20
    """Look-back days of the return that ranks sectors and stocks."""


type EtfGroup = Literal["index", "sector", "haven"]


class DynamicPoolSettings(_Settings):
    """Symbols added to the pool each day by rule, on top of the hand-made list."""

    enabled: bool = False
    """Turn the daily search on. Off, the pool is only the hand-made list."""
    file: str = "data/dynamic_pool.json"
    """Where the day's finds are kept; the backend and the broker both read it."""
    max_entries: Annotated[int, Field(ge=1, le=30)] = 10
    """Most dynamic symbols in the pool at once."""
    valid_days: Annotated[int, Field(ge=1, le=20)] = 5
    """Days a find stays in the pool before it must be found again."""
    min_market_cap_billion: Annotated[int, Field(ge=1, le=5000)] = 50
    """Smallest market value, in billions of US dollars."""
    min_price_usd: Annotated[int, Field(ge=1, le=1000)] = 5
    """Lowest share price."""
    min_dollar_volume_million: Annotated[int, Field(ge=1, le=10000)] = 25
    """Smallest average daily trading value over 20 days, in millions of US dollars."""
    strength_top_pct: Annotated[int, Field(ge=1, le=50)] = 10
    """A stock counts as a strength leader when its 20-day and 60-day return
    against SPY are both in this top share (percent) of the index."""


class CoreEtfSettings(_Settings):
    """The broad-market ETF held beside the stocks. Its weight
    follows the market's trend; the meeting reviews it once a week."""

    enabled: bool = False
    """Hold a core ETF. Off, no meeting reviews one and none is bought."""
    symbol: Symbol = "SPYM"
    """The ETF to hold; it must not be listed elsewhere in this file."""
    weak_weight_pct: Fraction = Decimal("0.20")
    """Target weight when SPY is clearly below its 200-day average."""
    middle_weight_pct: Fraction = Decimal("0.30")
    """The weight the meeting may choose instead of the rule's, with a reason."""
    strong_weight_pct: Fraction = Decimal("0.40")
    """Target weight when SPY is clearly above its 200-day average; also the most
    the broker lets the core ETF grow to by buying."""
    band_pct: Fraction = Decimal("0.02")
    """How far SPY must be from its 200-day average to count as clearly above or
    below; in between the target stays as it is."""
    drop_pct: Fraction = Decimal("0.07")
    """A fall of SPY this large over 5 sessions calls an extra review that may
    only cut or keep the weight."""
    drift_pct: Fraction = Decimal("0.05")
    """With the target unchanged, trade only once the weight is this far off."""

    @model_validator(mode="after")
    def _check_order(self) -> Self:
        if not (self.weak_weight_pct < self.middle_weight_pct < self.strong_weight_pct):
            raise ValueError("core weights must rise from weak to middle to strong")
        return self


class UniverseSettings(_Settings):
    """The eligible pool: the only symbols the consideration list may hold and
    the broker may buy."""

    stocks: dict[Symbol, StockInfo]
    """Stocks the broker may buy, each with its sector ETF."""
    etfs: dict[Symbol, EtfInfo]
    """ETFs the broker may buy, each with its group."""
    inverse_etfs: dict[Symbol, Symbol]
    """Maps each 1x inverse ETF to the index ETF it shorts, e.g. SH -> SPY."""
    seed: SeedSettings = SeedSettings()
    """How the consideration list is generated from the pool."""
    dynamic: DynamicPoolSettings = DynamicPoolSettings()
    """Symbols found each day by rule and added for a few days."""
    core: CoreEtfSettings = CoreEtfSettings()
    """The broad-market ETF held beside the stocks."""

    @model_validator(mode="after")
    def _check_groups(self) -> Self:
        listed = {*self.stocks, *self.etfs, *self.inverse_etfs}
        if self.core.enabled and self.core.symbol in listed:
            raise ValueError(
                f"{self.core.symbol} is the core ETF, so it cannot be listed elsewhere"
            )
        seen: set[str] = set()
        for group in (set(self.stocks), set(self.etfs), set(self.inverse_etfs)):
            overlap = seen & group
            if overlap:
                raise ValueError(f"symbols listed in more than one group: {overlap}")
            seen |= group
        for inverse, underlying in self.inverse_etfs.items():
            if underlying not in self.etfs:
                raise ValueError(f"{inverse} maps to {underlying}, which is not an ETF")
        sectors = set(self.etfs_in("sector"))
        for stock, info in self.stocks.items():
            if info.sector not in sectors:
                raise ValueError(
                    f"{stock} names sector {info.sector}, which is not a sector ETF"
                )
        return self

    def dynamic_entries(self) -> dict[str, DynamicEntry]:
        """Today's dynamic finds; never a symbol already in the hand-made pool."""
        if not self.dynamic.enabled:
            return {}
        found = load_dynamic(self.dynamic.file, set(self.etfs_in("sector")))
        known = {*self.stocks, *self.etfs, *self.inverse_etfs}
        return {s: e for s, e in found.items() if s not in known}

    def sector_of(self, symbol: str) -> str | None:
        info = self.stocks.get(symbol)
        if info is not None:
            return info.sector
        entry = self.dynamic_entries().get(symbol)
        return None if entry is None else entry.sector

    def etfs_in(self, group: EtfGroup) -> tuple[str, ...]:
        return tuple(s for s, info in self.etfs.items() if info.group == group)

    def list_pool(self) -> tuple[str, ...]:
        """Symbols the consideration list may hold: ETFs first, then stocks."""
        return (*self.etfs, *self.stocks, *self.dynamic_entries())

    def pick_pool(self) -> tuple[str, ...]:
        """What the list review may pick. With a core ETF the broad market has its
        own review, so index ETFs are not analysed like single stocks."""
        if not self.core.enabled:
            return self.list_pool()
        index = set(self.etfs_in("index"))
        return tuple(s for s in self.list_pool() if s not in index)

    def is_core(self, symbol: str) -> bool:
        return self.core.enabled and symbol == self.core.symbol

    def asset_class(self, symbol: str) -> AssetClass | None:
        if self.is_core(symbol):
            return AssetClass.ETF
        if symbol in self.stocks or symbol in self.dynamic_entries():
            return AssetClass.STOCK
        if symbol in self.etfs:
            return AssetClass.ETF
        if symbol in self.inverse_etfs:
            return AssetClass.INVERSE_ETF
        return None

    def is_buyable(self, symbol: str) -> bool:
        return self.asset_class(symbol) is not None


class FakeBrokerSettings(_Settings):
    initial_cash_usd: PositiveDecimal
    """Starting cash of the in-memory fake account."""
    quotes_usd: dict[Symbol, PositiveDecimal]
    """Fixed quote per symbol the fake broker answers with."""
    earnings_dates: dict[Symbol, date] = Field(default_factory=dict)
    """Fake earnings dates, for tests of the earnings blackout."""


class MoomooBrokerSettings(_Settings):
    """moomoo OpenD, on a paper account or, when you choose it, a real one."""

    host: str = Field(min_length=1)
    """OpenD host; file-only."""
    port: Annotated[int, Field(ge=1, le=65535)]
    """OpenD port; file-only."""
    trd_env: Literal["SIMULATE", "REAL"]
    """SIMULATE trades a paper account. REAL trades real money: it needs a named
    account, its own db_path, and trading unlocked by hand in OpenD. File-only."""
    security_firm: str | None = None
    """e.g. FUTUAU for moomoo Australia; None lets OpenD choose."""
    acc_id: int | None = None
    """Account id from OpenD, required for REAL; keep it in config/local only,
    never in git."""

    @model_validator(mode="after")
    def _check_real_account(self) -> Self:
        # Without an id the SDK takes the first real account it finds.
        if self.trd_env == "REAL" and not self.acc_id:
            raise ValueError("trd_env REAL needs acc_id, the account to trade")
        return self


class BrokerSettings(_Settings):
    adapter: Literal["fake", "moomoo"]
    """fake keeps a memory account; moomoo talks to OpenD. File-only."""
    readonly_port: Annotated[int, Field(ge=1024, le=65535)]
    """Port of the read-only broker gateway."""
    trading_port: Annotated[int, Field(ge=1024, le=65535)]
    """Port of the trading broker gateway."""
    db_path: Path
    """Relative paths resolve against the project root."""
    stop_file: Path
    """Relative paths resolve against the project root."""
    virtual_capital_usd: PositiveDecimal | None
    """A number keeps a virtual ledger of that much USD (moomoo only); null sizes
    from the whole broker account. File-only: it sizes every position."""
    allow_fractional_shares: bool
    """Let orders carry fractional share counts."""
    broker_call_timeout_s: Annotated[float, Field(gt=0, le=600)]
    """A broker call slower than this is abandoned; an order send becomes uncertain."""
    order_poll_interval_s: Annotated[float, Field(gt=0, le=3600)]
    """Seconds between background order reconciliation rounds."""
    unconfirmed_order_grace_s: Annotated[int, Field(ge=0, le=86400)]
    """Seconds the broker may not know an unconfirmed order before it is lost."""
    fake: FakeBrokerSettings | None = None
    """Needed by the fake adapter."""
    moomoo: MoomooBrokerSettings | None = None
    """Needed by the moomoo adapter."""

    @model_validator(mode="after")
    def _check_adapter_section(self) -> Self:
        if self.adapter == "fake" and self.fake is None:
            raise ValueError("the fake adapter needs a fake section")
        if self.adapter != "moomoo" and self.virtual_capital_usd is not None:
            # Only an adapter that keeps its own ledger of the system's
            # gains and losses may cap capital; otherwise the halts watch a
            # capped number that cannot fall.
            raise ValueError(
                "virtual_capital_usd is only for the moomoo adapter, which keeps "
                "its own ledger"
            )
        if self.adapter == "moomoo" and self.moomoo is None:
            raise ValueError("the moomoo adapter needs a moomoo section")
        if self.readonly_port == self.trading_port:
            raise ValueError("readonly_port and trading_port must differ")
        return self


class ConfigMissingError(Exception):
    pass


def _read_yaml[T: BaseModel](model: type[T], path: Path) -> T:
    with path.open(encoding="utf-8") as handle:
        return model.model_validate(yaml.safe_load(handle))


def load_settings[T: BaseModel](model: type[T], name: str, config_dir: Path) -> T:
    """Load ``config_dir/local/<name>.yaml``, the personal config."""
    path = config_dir / "local" / f"{name}.yaml"
    if not path.is_file():
        raise ConfigMissingError(
            f"missing {path}: copy config/{name}.example.yaml to "
            f"config/local/{name}.yaml and edit it"
        )
    return _read_yaml(model, path)


def load_example_settings[T: BaseModel](
    model: type[T], name: str, config_dir: Path
) -> T:
    """Load ``config_dir/<name>.example.yaml``; for tests and documentation."""
    return _read_yaml(model, config_dir / f"{name}.example.yaml")
