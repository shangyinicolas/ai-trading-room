from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from core.domain import AssetClass
from core.settings import (
    BrokerSettings,
    ConfigMissingError,
    RiskSettings,
    UniverseSettings,
    load_example_settings,
    load_settings,
)

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


def _risk_values() -> dict[str, Any]:
    return load_example_settings(RiskSettings, "risk", CONFIG_DIR).model_dump(
        mode="json"
    )


def test_example_configs_validate() -> None:
    risk = load_example_settings(RiskSettings, "risk", CONFIG_DIR)
    universe = load_example_settings(UniverseSettings, "universe", CONFIG_DIR)
    broker = load_example_settings(BrokerSettings, "broker", CONFIG_DIR)
    assert risk.daily_loss_halt_pct == Decimal("0.02")
    assert risk.max_drawdown_halt_pct == Decimal("0.10")
    assert universe.inverse_etfs == {"SH": "SPY", "PSQ": "QQQ"}
    assert broker.adapter == "fake"


def test_load_settings_missing_local_file_names_example(tmp_path: Path) -> None:
    with pytest.raises(ConfigMissingError) as excinfo:
        load_settings(RiskSettings, "risk", tmp_path)
    message = str(excinfo.value)
    assert "config/risk.example.yaml" in message
    assert "config/local/risk.yaml" in message


def test_load_settings_reads_local_file(tmp_path: Path) -> None:
    (tmp_path / "local").mkdir()
    example = (CONFIG_DIR / "risk.example.yaml").read_text(encoding="utf-8")
    (tmp_path / "local" / "risk.yaml").write_text(example, encoding="utf-8")
    assert load_settings(RiskSettings, "risk", tmp_path).max_positions == 5


def test_risk_settings_rejects_percent_written_as_whole_number() -> None:
    values = _risk_values() | {"daily_loss_halt_pct": "2"}
    with pytest.raises(ValidationError):
        RiskSettings.model_validate(values)


def test_risk_settings_rejects_float_input() -> None:
    values = _risk_values() | {"daily_loss_halt_pct": 0.02}
    with pytest.raises(ValidationError):
        RiskSettings.model_validate(values)


def test_risk_settings_rejects_zero_max_positions() -> None:
    values = _risk_values() | {"max_positions": 0}
    with pytest.raises(ValidationError):
        RiskSettings.model_validate(values)


def test_risk_settings_allows_zero_earnings_blackout() -> None:
    values = _risk_values() | {"earnings_blackout_trading_days": 0}
    assert RiskSettings.model_validate(values).earnings_blackout_trading_days == 0


def _pool(
    stocks: dict[str, str], etfs: dict[str, str], inverse: dict[str, str]
) -> dict[str, Any]:
    return {
        "stocks": {s: {"sector": sector} for s, sector in stocks.items()},
        "etfs": {e: {"group": group} for e, group in etfs.items()},
        "inverse_etfs": inverse,
    }


def test_universe_rejects_overlapping_groups() -> None:
    with pytest.raises(ValidationError):
        UniverseSettings.model_validate(
            _pool({"SPY": "XLK"}, {"SPY": "index", "XLK": "sector"}, {})
        )


def test_universe_rejects_inverse_with_unknown_underlying() -> None:
    with pytest.raises(ValidationError):
        UniverseSettings.model_validate(_pool({}, {"SPY": "index"}, {"PSQ": "QQQ"}))


def test_universe_rejects_lowercase_symbol() -> None:
    with pytest.raises(ValidationError):
        UniverseSettings.model_validate(_pool({"aapl": "XLK"}, {"XLK": "sector"}, {}))


def test_universe_pool_shape() -> None:
    u = UniverseSettings.model_validate(
        {
            "etfs": {
                "SPY": {"group": "index"},
                "XLE": {"group": "sector", "name": "Energy"},
                "TLT": {"group": "haven"},
            },
            "stocks": {"XOM": {"sector": "XLE"}},
            "inverse_etfs": {"SH": "SPY"},
        }
    )
    assert u.sector_of("XOM") == "XLE"
    assert u.sector_of("SPY") is None
    assert u.etfs_in("sector") == ("XLE",)
    assert u.list_pool() == ("SPY", "XLE", "TLT", "XOM")
    assert u.is_buyable("SH")
    assert u.asset_class("XOM") is AssetClass.STOCK
    assert u.seed.top_sectors == 3


def test_stock_sector_must_be_a_sector_etf() -> None:
    with pytest.raises(ValidationError, match="XLK"):
        UniverseSettings.model_validate(_pool({"AAPL": "XLK"}, {"SPY": "index"}, {}))
    with pytest.raises(ValidationError, match="SPY"):
        UniverseSettings.model_validate(_pool({"AAPL": "SPY"}, {"SPY": "index"}, {}))


def test_example_universe_is_a_broad_pool() -> None:
    u = load_example_settings(UniverseSettings, "universe", CONFIG_DIR)
    sectors = u.etfs_in("sector")
    assert len(sectors) == 11
    assert {"SPY", "QQQ", "TLT", "GLD"} <= set(u.etfs)
    assert len(u.stocks) >= 50
    for sector in sectors:
        assert sum(1 for s in u.stocks if u.sector_of(s) == sector) >= 2, sector


def test_universe_asset_class_lookup() -> None:
    universe = load_example_settings(UniverseSettings, "universe", CONFIG_DIR)
    assert universe.asset_class("SH") is AssetClass.INVERSE_ETF
    assert universe.asset_class("SPY") is AssetClass.ETF
    assert universe.asset_class("NVDA") is AssetClass.STOCK
    assert universe.asset_class("ZZZZ") is None
    assert universe.is_buyable("PSQ")
    assert not universe.is_buyable("ZZZZ")


def test_broker_settings_requires_fake_section_for_fake_adapter() -> None:
    values = load_example_settings(BrokerSettings, "broker", CONFIG_DIR).model_dump(
        mode="json"
    )
    values["fake"] = None
    with pytest.raises(ValidationError):
        BrokerSettings.model_validate(values)
