#!/usr/bin/env python3
"""Tests for the Cardmarket (EUR) price source.

Run with:

    python3 -m unittest discover -s skills/swu-review/tests -v

The fixtures are synthetic: no network access and no dependency on the local
``data/cm/`` cache, so the suite is deterministic on any machine.
"""

import sys
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Optional, cast

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))
from support import SYNTHETIC_CARD_DB, SYNTHETIC_DECK  # noqa: E402

SKILL_DIR = TESTS_DIR.parent
REPO_ROOT = SKILL_DIR.parents[1]
SCRIPTS_DIR = SKILL_DIR / "scripts"

sys.path.insert(0, str(SCRIPTS_DIR))

import cardmarket  # noqa: E402  (fails first: RED)
from analysis import AnalysisDocument  # noqa: E402
from infrastructure.card_repository import CardData, Identity  # noqa: E402

FIXTURES_DIR = TESTS_DIR / "fixtures"
CASE = SYNTHETIC_DECK
CARD_DB = SYNTHETIC_CARD_DB
SCHEMA_PATH = SKILL_DIR / "analysis.schema.json"
FIXED_TIME = "2026-11-03T00:00:00Z"

CATALOG: cardmarket.RawCatalog = cast(cardmarket.RawCatalog, {
    "version": 1,
    "createdAt": "2026-11-04T13:23:48+0100",
    "products": [
        # Same metacard (100) in the base and the "Extras" expansion.
        {"idProduct": 1, "name": "Yoda, My Ally is the Force",
         "idCategory": 1644, "idExpansion": 6105, "idMetacard": 100},
        # Hyperspace printing: also non-foil, more expensive.
        {"idProduct": 2, "name": "Yoda, My Ally is the Force",
         "idCategory": 1644, "idExpansion": 6105, "idMetacard": 100},
        # Foil-only printing: must never win the "cheapest non-foil" rule.
        {"idProduct": 3, "name": "Yoda, My Ally is the Force",
         "idCategory": 1644, "idExpansion": 6188, "idMetacard": 100},
        # Bases are sold as "<base> // <token>", four token variants.
        {"idProduct": 4, "name": "Chopper Base // Shield Token",
         "idCategory": 1644, "idExpansion": 5995, "idMetacard": 200},
        {"idProduct": 5, "name": "Chopper Base // X-Wing Token",
         "idCategory": 1644, "idExpansion": 5995, "idMetacard": 201},
        # Same name, different set: must not match LOF.
        {"idProduct": 6, "name": "Yoda, My Ally is the Force",
         "idCategory": 1644, "idExpansion": 9999, "idMetacard": 300},
        # A synthetic HMW card, used by the positive EUR coverage test.
        {"idProduct": 7, "name": "Synthetic Unit 01",
         "idCategory": 1644, "idExpansion": 7000, "idMetacard": 400},
    ],
})

PRICES: cardmarket.RawPriceGuide = cast(cardmarket.RawPriceGuide, {
    "version": 1,
    "createdAt": "2026-11-05T02:50:26+0100",
    "priceGuides": [
        {"idProduct": 1, "avg": 5.35, "low": 3.0, "trend": 4.44},
        {"idProduct": 2, "avg": 7.63, "low": 9.95, "trend": 10.64},
        {"idProduct": 3, "avg": None, "low": None, "trend": 0,
         "avg-foil": None, "low-foil": None, "trend-foil": 10.53},
        {"idProduct": 4, "avg": 0.14, "low": 0.05, "trend": 0.12},
        {"idProduct": 5, "avg": 0.11, "low": 0.04, "trend": 0.09},
        {"idProduct": 6, "avg": 80.0, "low": 70.0, "trend": 99.0},
        {"idProduct": 7, "avg": 2.75, "low": 2.0, "trend": 2.50},
    ],
})

SET_EXPANSIONS = {"LOF": [6105, 6188], "JTL": [5995], "HMW": [7000]}

CARD_DB_MIN: dict[Identity, CardData] = {
    ("Yoda", "My Ally is the Force"): {"set": "LOF", "type": "Unit"},
    ("Chopper Base", "Atollon"): {"set": "JTL", "type": "Base"},
}


def make_index(
    catalog: object,
    prices: object,
    set_expansions: Optional[Mapping[str, Sequence[int]]] = None,
) -> cardmarket.CardmarketIndex:
    return cardmarket.CardmarketIndex(
        cast(Optional[cardmarket.RawCatalog], catalog),
        cast(Optional[cardmarket.RawPriceGuide], prices),
        set_expansions,
    )


def index() -> cardmarket.CardmarketIndex:
    return make_index(CATALOG, PRICES, SET_EXPANSIONS)


class NormalizeTest(unittest.TestCase):
    def test_ignores_case_punctuation_and_accents(self) -> None:
        self.assertEqual(
            cardmarket.normalize("Yoda’s Lightsaber – Édition"),
            cardmarket.normalize("yodas lightsaber edition"),
        )


class QuoteTest(unittest.TestCase):
    def test_returns_cheapest_non_foil_trend(self) -> None:
        quote = cast(
            cardmarket.Quote,
            index().quote("LOF", "Yoda", "My Ally is the Force"),
        )
        self.assertEqual(quote["trend"], 4.44)
        self.assertEqual(quote["low"], 3.0)
        self.assertEqual(quote["id_product"], 1)

    def test_foil_only_printing_is_ignored(self) -> None:
        quote = cast(
            cardmarket.Quote,
            index().quote("LOF", "Yoda", "My Ally is the Force"),
        )
        self.assertNotEqual(quote["id_product"], 3)

    def test_does_not_mix_sets(self) -> None:
        quote = cast(
            cardmarket.Quote,
            index().quote("LOF", "Yoda", "My Ally is the Force"),
        )
        self.assertNotEqual(quote["trend"], 99.0)

    def test_base_matches_double_sided_token_products(self) -> None:
        quote = cast(
            cardmarket.Quote,
            index().quote("JTL", "Chopper Base", "Atollon", "Base"),
        )
        self.assertEqual(quote["trend"], 0.09)
        self.assertEqual(quote["id_product"], 5)

    def test_base_also_matches_a_plain_name_product(self) -> None:
        catalog = {
            "products": [
                {"idProduct": 10, "name": "Colossus", "idExpansion": 5995,
                 "idMetacard": 400},
            ],
            "createdAt": "2026-11-04T13:23:48+0100",
        }
        prices = {
            "priceGuides": [{"idProduct": 10, "trend": 0.21, "low": 0.02}],
            "createdAt": "2026-11-05T02:50:26+0100",
        }
        idx = make_index(catalog, prices, SET_EXPANSIONS)
        quote = cast(
            cardmarket.Quote,
            idx.quote("JTL", "Colossus", "Castilon", "Base"),
        )
        self.assertEqual(quote["trend"], 0.21)
        self.assertEqual(quote["id_product"], 10)

    def test_unknown_card_returns_none(self) -> None:
        self.assertIsNone(index().quote("LOF", "Darth Vader", "Might of the Empire"))

    def test_empty_quotes_are_not_reported(self) -> None:
        catalog = {
            "products": [
                {"idProduct": 9, "name": "No Price", "idExpansion": 6105,
                 "idMetacard": 900},
            ],
            "createdAt": "2026-11-04T13:23:48+0100",
        }
        prices = {"priceGuides": [{"idProduct": 9, "trend": 0}],
                  "createdAt": "2026-11-05T02:50:26+0100"}
        idx = make_index(catalog, prices, SET_EXPANSIONS)
        self.assertIsNone(idx.quote("LOF", "No Price"))

    def test_invalid_and_negative_prices_are_ignored(self) -> None:
        catalog = {
            "products": [
                {"idProduct": 1, "name": "Yoda, My Ally is the Force",
                 "idExpansion": 6105, "idMetacard": 100},
                {"idProduct": 2, "name": "Yoda, My Ally is the Force",
                 "idExpansion": 6105, "idMetacard": 100},
                {"idProduct": 3, "name": "Yoda, My Ally is the Force",
                 "idExpansion": 6105, "idMetacard": 100},
                {"idProduct": 4, "name": "Yoda, My Ally is the Force",
                 "idExpansion": 6105, "idMetacard": 100},
            ],
        }
        prices = {
            "priceGuides": [
                {"idProduct": 1, "trend": None, "low": 1.0},
                {"idProduct": 2, "trend": -3, "low": "bad"},
                {"idProduct": 3, "trend": 4.44, "low": "bad"},
            ],
        }
        idx = make_index(catalog, prices, SET_EXPANSIONS)
        quote = cast(
            cardmarket.Quote,
            idx.quote("LOF", "Yoda", "My Ally is the Force"),
        )
        self.assertEqual(quote["trend"], 4.44)
        self.assertIsNone(quote["low"])
        self.assertEqual(quote["id_product"], 3)

    def test_empty_catalog_and_price_guide_are_safe(self) -> None:
        idx = make_index(None, None)
        self.assertEqual(idx.snapshot, "unknown")
        self.assertIsNone(idx.quote("LOF", "Yoda", "My Ally is the Force"))
        result = idx.price_deck(
            {("Yoda", "My Ally is the Force"): 1},
            {("Yoda", "My Ally is the Force"): {"set": "LOF", "type": "Unit"}},
        )
        self.assertEqual(result["total"], 0.0)
        self.assertEqual(result["priced_slots"], 0)
        self.assertEqual(result["coverage_pct"], 0.0)

    def test_missing_products_and_price_rows_are_safe(self) -> None:
        idx = make_index({}, {})
        self.assertEqual(idx.snapshot, "unknown")
        self.assertIsNone(idx.quote("LOF", "Yoda", "My Ally is the Force"))

    def test_matched_product_without_price_row_is_ignored(self) -> None:
        catalog = {
            "products": [
                {"idProduct": 9, "name": "No Price", "idExpansion": 6105,
                 "idMetacard": 900},
            ],
        }
        idx = make_index(catalog, {"priceGuides": []}, SET_EXPANSIONS)
        self.assertIsNone(idx.quote("LOF", "No Price"))


class SnapshotTest(unittest.TestCase):
    def test_snapshot_is_the_price_guide_date(self) -> None:
        self.assertEqual(index().snapshot, "2026-11-05")

    def test_malformed_or_missing_created_at_is_unknown(self) -> None:
        self.assertEqual(
            make_index(None, {"createdAt": "soon"}).snapshot,
            "unknown",
        )
        self.assertEqual(
            make_index(None, {"priceGuides": []}).snapshot,
            "unknown",
        )


class DeckPriceTest(unittest.TestCase):
    def test_totals_copies_and_reports_coverage(self) -> None:
        result = index().price_deck(
            {
                ("Yoda", "My Ally is the Force"): 2,
                ("Chopper Base", "Atollon"): 1,
            },
            CARD_DB_MIN,
        )
        self.assertEqual(result["currency"], "EUR")
        self.assertEqual(result["total"], 8.97)
        self.assertEqual(result["priced_slots"], 3)
        self.assertEqual(result["coverage_pct"], 100.0)
        self.assertEqual(result["source"], "Cardmarket price guide")
        self.assertEqual(result["snapshot"], "2026-11-05")
        self.assertEqual(result["basis"], "cheapest non-foil trend")

    def test_unpriced_cards_lower_coverage_without_breaking_total(self) -> None:
        result = index().price_deck(
            {
                ("Yoda", "My Ally is the Force"): 1,
                ("Missing", ""): 1,
            },
            {
                ("Yoda", "My Ally is the Force"): {"set": "LOF", "type": "Unit"},
                ("Missing", ""): {"set": "LOF", "type": "Unit"},
            },
        )
        self.assertEqual(result["total"], 4.44)
        self.assertEqual(result["priced_slots"], 1)
        self.assertEqual(result["coverage_pct"], 50.0)

    def test_key_absent_from_card_db_is_unpriced(self) -> None:
        result = index().price_deck(
            {
                ("Yoda", "My Ally is the Force"): 1,
                ("Absent", ""): 1,
            },
            {
                ("Yoda", "My Ally is the Force"): {"set": "LOF", "type": "Unit"},
            },
        )
        self.assertEqual(result["total"], 4.44)
        self.assertEqual(result["priced_slots"], 1)
        self.assertEqual(result["coverage_pct"], 50.0)


class LoadIndexTest(unittest.TestCase):
    def test_returns_none_when_cache_is_absent(self) -> None:
        self.assertIsNone(cardmarket.load_index(Path("/nonexistent/cm")))


class FetchScriptTest(unittest.TestCase):
    def test_writes_a_cache_that_load_index_can_read(self) -> None:
        import tempfile
        from unittest import mock

        import fetch_prices_cm

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                fetch_prices_cm, "fetch_json", side_effect=[CATALOG, PRICES]
            ):
                summary = fetch_prices_cm.fetch_prices(tmp)

            self.assertEqual(summary["products"], len(CATALOG["products"]))
            self.assertEqual(summary["quotes"], len(PRICES["priceGuides"]))
            self.assertEqual(summary["price_snapshot"], "2026-11-05")

            loaded = cardmarket.load_index(tmp)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.snapshot, "2026-11-05")
            quote = cast(
                cardmarket.Quote,
                loaded.quote("LOF", "Yoda", "My Ally is the Force"),
            )
            self.assertEqual(quote["trend"], 4.44)


class AnalysisIntegrationTest(unittest.TestCase):
    def build(
        self,
        cm_index: Optional[cardmarket.CardmarketIndex],
    ) -> AnalysisDocument:
        import analysis

        return cast(
            AnalysisDocument,
            analysis.build_analysis(
                CASE,
                card_db_path=CARD_DB,
                generated_at=FIXED_TIME,
                cm_index=cm_index,
            ),
        )

    def test_price_eur_block_is_added_when_index_is_given(self) -> None:
        out = self.build(index())
        block = out["composition"]["price_eur"]
        self.assertEqual(block["currency"], "EUR")
        self.assertEqual(block["source"], "Cardmarket price guide")
        self.assertEqual(block["snapshot"], "2026-11-05")
        self.assertEqual(block["priced_slots"], 3)
        self.assertEqual(block["total"], 7.5)
        self.assertEqual(block["coverage_pct"], 6.0)

    def test_price_eur_is_zero_when_no_product_matches(self) -> None:
        no_hmw = make_index(
            CATALOG, PRICES, {"LOF": [6105, 6188], "JTL": [5995]}
        )
        out = self.build(no_hmw)
        block = out["composition"]["price_eur"]
        self.assertEqual(block["priced_slots"], 0)
        self.assertEqual(block["total"], 0.0)
        self.assertEqual(block["coverage_pct"], 0.0)

    def test_no_price_eur_block_without_index(self) -> None:
        out = self.build(None)
        self.assertNotIn("price_eur", out["composition"])

    def test_schema_accepts_price_eur(self) -> None:
        import json

        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema not installed")

        with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
            schema = json.load(f)
        jsonschema.validate(instance=self.build(index()), schema=schema)


if __name__ == "__main__":
    unittest.main()
