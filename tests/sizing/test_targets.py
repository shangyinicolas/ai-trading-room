from decimal import Decimal

import pytest

from core.domain import AssetClass, Rating
from core.settings import RiskSettings, UniverseSettings
from sizing.targets import (
    bracket_prices,
    inverse_etf_to_buy,
    max_weight_pct,
    target_weight_pct,
)


@pytest.mark.parametrize(
    ("rating", "expected"),
    [
        (Rating.BUY, Decimal("0.20")),
        (Rating.OVERWEIGHT, Decimal("0.12")),
        (Rating.HOLD, Decimal("0.10")),
        (Rating.UNDERWEIGHT, Decimal("0.05")),
        (Rating.SELL, Decimal("0")),
        (Rating.REVIEW, Decimal("0.10")),
    ],
)
def test_target_weight_mapping_for_every_rating(
    rating: Rating, expected: Decimal
) -> None:
    assert target_weight_pct(rating, Decimal("0.20"), Decimal("0.10")) == expected


@pytest.mark.parametrize(
    ("asset_class", "expected"),
    [
        (AssetClass.STOCK, Decimal("0.20")),
        (AssetClass.ETF, Decimal("0.25")),
        (AssetClass.INVERSE_ETF, Decimal("0.05")),
    ],
)
def test_max_weight_by_asset_class(
    asset_class: AssetClass, expected: Decimal, risk: RiskSettings
) -> None:
    assert max_weight_pct(asset_class, risk) == expected


def test_inverse_etf_bought_only_when_index_not_held(
    universe: UniverseSettings,
) -> None:
    assert inverse_etf_to_buy("SPY", Rating.SELL, frozenset(), universe) == "SH"
    assert inverse_etf_to_buy("QQQ", Rating.UNDERWEIGHT, frozenset(), universe) == (
        "PSQ"
    )
    assert inverse_etf_to_buy("SPY", Rating.SELL, frozenset({"SPY"}), universe) is None


def test_inverse_etf_not_bought_on_hold_rating(universe: UniverseSettings) -> None:
    assert inverse_etf_to_buy("SPY", Rating.HOLD, frozenset(), universe) is None


def test_inverse_etf_not_bought_for_stock(universe: UniverseSettings) -> None:
    assert inverse_etf_to_buy("NVDA", Rating.SELL, frozenset(), universe) is None


def test_bracket_prices_use_atr_multiples(risk: RiskSettings) -> None:
    assert bracket_prices(Decimal("100"), Decimal("5"), risk) == (
        Decimal("90"),
        Decimal("115"),
    )


def test_bracket_prices_rejects_non_positive_stop(risk: RiskSettings) -> None:
    with pytest.raises(ValueError, match="stop"):
        bracket_prices(Decimal("10"), Decimal("5"), risk)
