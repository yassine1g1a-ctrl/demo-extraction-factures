"""Extracteurs de factures : mêmes entrées, mêmes sorties, deux implémentations."""

from __future__ import annotations

import os

try:  # lit le fichier .env s'il existe (clés d'API), sans écraser l'environnement
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from .base import ExtractionError, Extractor, ExtractorUnavailable, Facture
from .gemini import GeminiExtractor
from .llm import LLMExtractor
from .rules import RuleExtractor

__all__ = [
    "ExtractionError", "Extractor", "ExtractorUnavailable", "Facture",
    "GeminiExtractor", "LLMExtractor", "RuleExtractor", "get_extractor",
]


def get_extractor(mode: str | None = None) -> Extractor:
    """Choisit l'extracteur. `mode` : "rules" (défaut), "llm" ou "auto".

    - rules : regex, sans réseau.
    - llm   : API Anthropic ; erreur si ANTHROPIC_API_KEY est absente.
    - gemini : API Gemini (Google) ; erreur si GEMINI_API_KEY est absente.
    - auto  : llm si ANTHROPIC_API_KEY existe, sinon gemini si GEMINI_API_KEY existe, sinon rules.
    """
    mode = (mode or os.environ.get("EXTRACTOR") or "rules").lower()
    if mode == "auto":
        if os.environ.get("ANTHROPIC_API_KEY"):
            mode = "llm"
        elif os.environ.get("GEMINI_API_KEY"):
            mode = "gemini"
        else:
            mode = "rules"
    if mode == "rules":
        return RuleExtractor()
    if mode == "llm":
        return LLMExtractor()
    if mode == "gemini":
        return GeminiExtractor()
    raise ValueError(f"Mode d'extraction inconnu : {mode!r} (rules, llm, gemini ou auto)")
