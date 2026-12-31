"""Rating to target weight rules."""

from decimal import Decimal

from core.domain import AssetClass, Rating
from core.settings import RiskSettings, UniverseSettings

_OVERWEIGHT_FRACTION = Decimal("0.6")


def max_weight_pct(asset_class: AssetClass, risk: RiskSettings) -> Decimal:
    """Largest allowed weight of one position of ``asset_class``."""
    match asset_class:
        case AssetClass.STOCK:
            return risk.stock_max_weight_pct
        case AssetClass.ETF:
            return risk.etf_max_weight_pct
        case AssetClass.INVERSE_ETF:
            return risk.inverse_etf_max_weight_pct


def target_weight_pct(
    rating: Rating, max_weight_pct: Decimal, current_weight_pct: Decimal
) -> Decimal:
    """Target weight for ``rating``, with the symbol's cap counted as 100%."""
    match rating:
        case Rating.BUY:
            return max_weight_pct
        case Rating.OVERWEIGHT:
            return max_weight_pct * _OVERWEIGHT_FRACTION
        case Rating.HOLD | Rating.REVIEW:
            return current_weight_pct
        case Rating.UNDERWEIGHT:
            return current_weight_pct / 2
        case Rating.SELL:
            return Decimal(0)


def inverse_etf_to_buy(
    index_symbol: str,
    rating: Rating,
    held_symbols: frozenset[str],
    universe: UniverseSettings,
) -> str | None:
    """Inverse ETF to buy for a bearish index rating, or None.

    Old design 6.3: only when the index ETF itself is not held, so the system
    never holds both sides of the same index.
    """
    if rating not in (Rating.SELL, Rating.UNDERWEIGHT):
        return None
    if index_symbol in held_symbols:
        return None
    for inverse, underlying in universe.inverse_etfs.items():
        if underlying == index_symbol:
            return inverse
    return None


def bracket_prices(
    entry_price_usd: Decimal, atr14_usd: Decimal, risk: RiskSettings
) -> tuple[Decimal, Decimal]:
    """Return (stop loss, take profit) prices around ``entry_price_usd``."""
    stop_usd = entry_price_usd - risk.stop_loss_atr_multiple * atr14_usd
    if stop_usd <= 0:
        raise ValueError(f"stop price {stop_usd} is not positive")
    take_profit_usd = entry_price_usd + risk.take_profit_atr_multiple * atr14_usd
    return stop_usd, take_profit_usd
