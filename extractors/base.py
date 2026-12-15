"""Interface commune aux extracteurs et utilitaires partagés."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, TypedDict

import pdfplumber


class Ligne(TypedDict):
    description: str
    quantite: float | None
    prix_unitaire: float | None
    total: float | None


class Facture(TypedDict):
    fournisseur: str | None
    siret: str | None
    numero: str | None
    date: str | None  # ISO 8601
    lignes: list[Ligne]
    total_ht: float | None
    tva: float | None
    total_ttc: float | None


class ExtractionError(RuntimeError):
    pass


class ExtractorUnavailable(RuntimeError):
    """L'extracteur demandé ne peut pas être utilisé (clé API absente, par exemple)."""


def pdf_text(path: Path) -> str:
    with pdfplumber.open(path) as pdf:
        return "\n".join((page.extract_text() or "") for page in pdf.pages)


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


def normaliser(brut: dict[str, Any]) -> Facture:
    """Met la sortie d'un extracteur au format `Facture` (types et SIRET sans espaces)."""
    siret = "".join(c for c in str(brut.get("siret") or "") if c.isdigit()) or None
    lignes: list[Ligne] = [
        {
            "description": str(l.get("description") or "").strip(),
            "quantite": _num(l.get("quantite")),
            "prix_unitaire": _num(l.get("prix_unitaire")),
            "total": _num(l.get("total")),
        }
        for l in (brut.get("lignes") or [])
        if isinstance(l, dict)
    ]
    texte = lambda k: (str(brut[k]).strip() or None) if brut.get(k) is not None else None  # noqa: E731
    return {
        "fournisseur": texte("fournisseur"),
        "siret": siret,
        "numero": texte("numero"),
        "date": texte("date"),
        "lignes": lignes,
        "total_ht": _num(brut.get("total_ht")),
        "tva": _num(brut.get("tva")),
        "total_ttc": _num(brut.get("total_ttc")),
    }


class Extractor(ABC):
    name: str

    @abstractmethod
    def extract(self, pdf_path: Path) -> Facture:
        """Lit un PDF de facture et renvoie les champs extraits."""
