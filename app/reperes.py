"""Aperçu de la première page d'une facture et position des valeurs extraites sur cette page.

Sert à l'écran de contrôle : chaque valeur lue est surlignée à l'endroit où elle est imprimée, pour que
le contrôleur voie d'où vient la donnée. La recherche se fait sur les mots du PDF (pdfplumber), en
comparant les valeurs normalisées : montants et dates sont relus avec les mêmes fonctions que l'extracteur.
"""

from __future__ import annotations

import io
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

import pdfplumber

from extractors.rules import parse_date, parse_montant

MARGE_BAS = 36  # points gardés sous le dernier texte de la page
RESOLUTION = 150
MAX_MOTS = 6  # une valeur s'étend au plus sur 6 mots ("34 126,89 €", "18 novembre 2025"...)
MONTANTS = ("total_ht", "tva", "total_ttc")


def _texte(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).casefold()
    return "".join(c for c in s if not c.isspace())


def _hauteur_utile(page: Any) -> float:
    bas = max((c["bottom"] for c in page.chars), default=page.height)
    return min(page.height, bas + MARGE_BAS)


def _egal(champ: str, morceau: str, valeur: Any) -> bool:
    if champ in MONTANTS:
        try:
            m = parse_montant(morceau)
        except Exception:
            return False
        return m is not None and abs(m - float(valeur)) < 0.005
    if champ == "date":
        try:
            return parse_date(morceau) == valeur
        except Exception:
            return False
    if champ == "siret":
        # le morceau doit commencer et finir par des chiffres : "Chambéry SIRET 000..." n'est pas le SIRET
        return morceau[:1].isdigit() and morceau[-1:].isdigit() and "".join(c for c in morceau if c.isdigit()) == valeur
    return _texte(morceau) == _texte(str(valeur))


@lru_cache(maxsize=64)
def _mots(chemin: str, mtime: float) -> tuple[list[dict], float, float]:
    with pdfplumber.open(chemin) as pdf:
        page = pdf.pages[0]
        mots = page.extract_words(use_text_flow=True)
        return mots, page.width, _hauteur_utile(page)


def reperes(chemin: str | Path, donnees: dict[str, Any]) -> dict[str, list[float]]:
    """Boîte [x0, y0, x1, y1] de chaque champ, en fractions de l'aperçu (largeur, hauteur utile).

    Les montants prennent la dernière occurrence (les totaux sont en bas de page), le reste la première.
    Un champ introuvable est simplement absent du résultat.
    """
    chemin = str(chemin)
    mots, largeur, hauteur = _mots(chemin, Path(chemin).stat().st_mtime)
    out: dict[str, list[float]] = {}
    for champ, valeur in donnees.items():
        if champ == "lignes" or valeur in (None, ""):
            continue
        trouves = []
        for a in range(len(mots)):
            morceau = ""
            for b in range(a, min(a + MAX_MOTS, len(mots))):
                if abs(mots[b]["top"] - mots[a]["top"]) > 3:  # une valeur tient sur une seule ligne
                    break
                morceau = (morceau + " " + mots[b]["text"]).strip()
                if _egal(champ, morceau, valeur):
                    groupe = mots[a:b + 1]
                    # un "€" collé derrière un montant fait partie de la valeur affichée
                    if champ in MONTANTS and b + 1 < len(mots) and mots[b + 1]["text"] == "€":
                        groupe = mots[a:b + 2]
                    trouves.append([
                        min(m["x0"] for m in groupe) / largeur,
                        min(m["top"] for m in groupe) / hauteur,
                        min(1.0, (max(m["x1"] for m in groupe) + (3 if champ in MONTANTS else 0)) / largeur),
                        max(m["bottom"] for m in groupe) / hauteur,
                    ])
                    break
        if trouves:
            out[champ] = trouves[-1] if champ in MONTANTS else trouves[0]
    return out


def apercu_png(chemin: str | Path) -> bytes:
    """Première page en PNG, coupée sous le dernier texte (le bas des factures est souvent vide)."""
    with pdfplumber.open(str(chemin)) as pdf:
        page = pdf.pages[0]
        h = _hauteur_utile(page)
        image = page.crop((0, 0, page.width, h)).to_image(resolution=RESOLUTION).original
    tampon = io.BytesIO()
    image.save(tampon, format="PNG", optimize=False)
    return tampon.getvalue()
