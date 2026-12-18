"""Compatibility re-export of the domain card repository port.

The ``CardRepository`` protocol and its card types live in the domain layer;
this module keeps the historical infrastructure import path working.
"""

from domain.card_repository import CardData as CardData
from domain.card_repository import CardRepository as CardRepository
from domain.card_repository import Identity as Identity

__all__ = ["CardData", "CardRepository", "Identity"]
