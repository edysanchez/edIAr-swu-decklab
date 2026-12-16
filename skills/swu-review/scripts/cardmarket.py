#!/usr/bin/env python3
"""Cardmarket (EUR) price source for SWU cards.

Cardmarket publishes bulk product catalogs and price guides that anyone may
import into their own application. We use only those downloads; the website
itself blocks crawlers and is never scraped.

Two files drive everything:

* ``products_singles_21.json`` - product catalog (identity -> metacard/product)
* ``price_guide_21.json`` - latest price guide (product -> trend/low)

The catalog has one entry per printing (Normal, Hyperspace, Foil, ...) but does
not label the variant. A single card identity can therefore have several
products with the same name. To answer "what does this card cost?", we take the
cheapest **non-foil** ``trend`` among the products of its metacards. That is the
price a buyer would realistically pay, but it is not strictly the Normal
printing; the result carries ``basis`` to make that explicit. The price guide
has no language or seller-country dimension: each quote aggregates all print
languages, seller countries and conditions, and the catalog uses the English
canonical card name.

Bases are sold as ``"<base> // <token>"`` (one product per token variant) or by
their plain name, so they are matched by the name prefix before ``" // "`` and
then by the bare base name.

Everything here is pure data manipulation: :func:`load_index` is the only
function that touches the local cache.
"""

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Dict, List, Optional, Set, SupportsFloat, Tuple, TypedDict, cast

import constants as C
import swu_cards as sc
from infrastructure.card_repository import CardData

GAME_ID = C.CARDMARKET_GAME_ID
SET_EXPANSIONS = {
    set_code: tuple(expansions)
    for set_code, expansions in C.CARDMARKET_SET_EXPANSIONS.items()
}


class Quote(TypedDict):
    trend: float
    low: Optional[float]
    id_product: int


class PriceDeck(TypedDict):
    currency: str
    total: float
    priced_slots: int
    coverage_pct: float
    source: str
    snapshot: str
    basis: str


class RawProduct(TypedDict, total=False):
    """Expected shape of a catalog product row (not runtime-validated)."""

    idProduct: int
    name: str
    idExpansion: int
    idMetacard: int


class RawCatalog(TypedDict, total=False):
    """Expected shape of the Cardmarket catalog JSON (not runtime-validated)."""

    products: Sequence[RawProduct]


class RawPriceRow(TypedDict, total=False):
    """Expected shape of a price guide row (not runtime-validated)."""

    idProduct: int
    trend: object
    low: object


class RawPriceGuide(TypedDict, total=False):
    """Expected shape of the Cardmarket price JSON (not runtime-validated)."""

    createdAt: str
    priceGuides: Sequence[RawPriceRow]


def normalize(text: object) -> str:
    """Fold a card name to a comparison key.

    Accents are stripped, the text is lower-cased and everything that is not a
    letter or a digit becomes a single space. ``"Yoda’s – Édition"`` and
    ``"yodas edition"`` therefore compare equal.
    """
    folded = unicodedata.normalize("NFKD", str(text or ""))
    folded = folded.encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", folded).split())


def _positive(value: object) -> Optional[float]:
    """Return ``value`` as a positive float, or ``None`` when it is not a price."""
    if value is None:
        return None
    try:
        number = float(cast(SupportsFloat | str, value))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _snapshot_date(prices: Optional[RawPriceGuide]) -> str:
    """Extract the ``YYYY-MM-DD`` date from a price guide ``createdAt`` field."""
    if not prices:
        return "unknown"
    raw = str(prices.get("createdAt") or "")
    match = re.match(r"^(\d{4}-\d{2}-\d{2})", raw)
    return match.group(1) if match else "unknown"


class CardmarketIndex:
    """In-memory index from SWU card identity to a Cardmarket quote."""

    def __init__(
        self,
        catalog: Optional[RawCatalog],
        prices: Optional[RawPriceGuide],
        set_expansions: Optional[Mapping[str, Sequence[int]]] = None,
    ) -> None:
        self.set_expansions: Dict[str, Tuple[int, ...]] = {
            set_code: tuple(exps)
            for set_code, exps in (set_expansions or SET_EXPANSIONS).items()
        }
        self.snapshot = _snapshot_date(prices)

        self._prices: Dict[int, RawPriceRow] = {}
        price_rows: Sequence[RawPriceRow] = (
            prices.get("priceGuides") or [] if prices else []
        )
        for row in price_rows:
            row_id = row.get("idProduct")
            if row_id is not None:
                self._prices[row_id] = row

        # (set, idMetacard) -> [idProduct], (set, name) -> {idMetacard},
        # (set, base name) -> {idMetacard}.
        self._products: Dict[Tuple[str, int], List[int]] = {}
        self._by_name: Dict[Tuple[str, str], Set[int]] = {}
        self._by_base_prefix: Dict[Tuple[str, str], Set[int]] = {}

        products: Sequence[RawProduct] = (
            catalog.get("products") or [] if catalog else []
        )
        for product in products:
            expansion = product.get("idExpansion")
            metacard = product.get("idMetacard")
            product_id = product.get("idProduct")
            if not metacard or product_id is None:
                continue
            name = str(product.get("name") or "")
            for set_code, expansions in self.set_expansions.items():
                if expansion not in expansions:
                    continue
                self._products.setdefault((set_code, metacard), []).append(product_id)
                self._by_name.setdefault((set_code, normalize(name)), set()).add(metacard)
                if "//" in name:
                    prefix = normalize(name.split("//", 1)[0])
                    self._by_base_prefix.setdefault((set_code, prefix), set()).add(metacard)

    def quote(
        self,
        set_code: str,
        name: str,
        subtitle: str = "",
        card_type: str = "",
    ) -> Optional[Quote]:
        """Return the cheapest non-foil quote for a card identity.

        The result is ``{"trend", "low", "id_product"}`` or ``None`` when the
        card is unknown or has no usable non-foil price.
        """
        identity = normalize(f"{name} {subtitle}".strip())
        metacards = self._by_name.get((set_code, identity))

        if not metacards and str(card_type or "").strip().lower() == "base":
            base_name = normalize(name)
            metacards = self._by_base_prefix.get((set_code, base_name))
            if not metacards:
                metacards = self._by_name.get((set_code, base_name))

        if not metacards:
            return None

        best: Optional[Tuple[float, Optional[float], int]] = None
        for metacard in metacards:
            for product_id in self._products.get((set_code, metacard), []):
                row = self._prices.get(product_id)
                trend = _positive(row.get("trend") if row else None)
                if trend is None:
                    continue
                if best is None or trend < best[0]:
                    best = (
                        trend,
                        _positive(row.get("low") if row else None),
                        product_id,
                    )

        if best is None:
            return None
        return {"trend": best[0], "low": best[1], "id_product": best[2]}

    def price_deck(
        self,
        main_counts: Dict[Tuple[str, str], int],
        card_db: Dict[Tuple[str, str], CardData],
    ) -> PriceDeck:
        """Price a main deck keyed by ``(name, subtitle)``.

        ``card_db`` maps the same keys to cards carrying ``set`` and ``type``.
        Returns the EUR block used by ``composition.price_eur``.
        """
        n = sum(main_counts.values())
        total = Decimal("0")
        priced = 0

        for key, copies in main_counts.items():
            card = card_db.get(key)
            card_set = card.get("set", "") if card else ""
            card_type = card.get("type", "") if card else ""
            quote = self.quote(
                card_set,
                key[0],
                key[1] if len(key) > 1 else "",
                card_type,
            )
            if quote is None:
                continue
            total += Decimal(str(quote["trend"])) * copies
            priced += copies

        amount = total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return {
            "currency": C.CARDMARKET_PRICE_CURRENCY,
            "total": float(amount),
            "priced_slots": priced,
            "coverage_pct": round(priced / n * 100, 1) if n else 0.0,
            "source": C.CARDMARKET_PRICE_SOURCE,
            "snapshot": self.snapshot,
            "basis": C.CARDMARKET_PRICE_BASIS,
        }


def default_cache_dir() -> Path:
    """Default cache location: ``data/cm/``."""
    return sc.get_data_dir() / C.CARDMARKET_CACHE_DIR


def load_index(cache_dir: Optional[str | Path] = None) -> Optional[CardmarketIndex]:
    """Load a :class:`CardmarketIndex` from the local cache.

    Returns ``None`` when either bulk file is missing, so callers can run
    without the optional EUR source.
    """
    cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
    catalog_path = cache_dir / C.CARDMARKET_CATALOG_FILE
    prices_path = cache_dir / C.CARDMARKET_PRICE_FILE

    if not catalog_path.exists() or not prices_path.exists():
        return None

    with open(catalog_path, "r", encoding="utf-8") as f:
        catalog = cast(RawCatalog, json.load(f))
    with open(prices_path, "r", encoding="utf-8") as f:
        prices = cast(RawPriceGuide, json.load(f))

    return CardmarketIndex(catalog, prices, SET_EXPANSIONS)
