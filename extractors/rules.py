"""Extraction par expressions régulières. Aucun appel réseau.

Les règles couvrent les libellés courants (Total HT, Net à payer, Émise le...).
Une mise en page inconnue donnera des champs vides ou faux : c'est la limite de l'approche,
et c'est le rôle de la validation de le signaler.
"""

from __future__ import annotations

import re
from datetime import date
from itertools import combinations
from pathlib import Path

from .base import Extractor, Facture, Ligne, normaliser, pdf_text

MOIS = {
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
    "juillet": 7, "août": 8, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12,
    "decembre": 12,
}

_DATE = (
    r"(?:\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}"
    r"|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}(?:er)?\s+[A-Za-zéèûôÉ]+\s+\d{4})"
)
_DATE_LIBELLE = re.compile(
    r"(?:Date(?:\s+(?:d['’]émission|de\s+facture|de\s+facturation))?|Émise\s+le|Émis\s+le|Facture\s+du)"
    rf"\s*:?\s*({_DATE})",
    re.IGNORECASE,
)
_MONTANT = re.compile(r"\d{1,3}(?:[   .]\d{3})+(?:,\d{2})?|\d+(?:,\d{2})?")
_POURCENT = re.compile(r"\d+(?:,\d+)?\s*%")
_FORME = r"(?:SARL|SAS|SASU|EURL|SCOP|SNC|SA|EI)"
_FOURNISSEUR = re.compile(rf"^(?:FACTURE\s+)?(.+?\b{_FORME})\b")
_SIRET = re.compile(r"SIRET\s*:?\s*((?:\d[  ]?){14})")
_NUMERO = [
    re.compile(r"Facture\s*(?:n°|numéro|num\.?)?\s*:?\s*([A-Z0-9][A-Z0-9/\-]*\d[A-Z0-9/\-]*)", re.IGNORECASE),
    re.compile(r"\bn°\s*:?\s*([A-Z0-9][A-Z0-9/\-]*\d[A-Z0-9/\-]*)", re.IGNORECASE),
]
_TTC = re.compile(r"(?:Total|Montant)\s+TTC|Net\s+à\s+payer|Total\s+à\s+payer", re.IGNORECASE)
_HT = re.compile(r"(?:Total|Montant|Sous-total|Net)\s+HT\b", re.IGNORECASE)
_TVA = re.compile(r"\b(?:Total\s+|Montant\s+)?TVA\b", re.IGNORECASE)
_LIGNE_IGNOREE = re.compile(r"SIRET|IBAN|Tél|Échéance|TVA", re.IGNORECASE)
_GROUPE = re.compile(r"\d{1,3}(?: \d{3})+(?:,\d+)?|\d{1,3}(?:\.\d{3})+,\d+|\d+(?:[.,]\d+)?")


def parse_montant(texte: str) -> float:
    """'1 234,56' ou '1.234,56' ou '1234,56' -> 1234.56."""
    s = re.sub(r"[   ]", "", texte)
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    return round(float(s), 2)


def parse_date(texte: str) -> str | None:
    """Convertit une date française ou ISO en 'YYYY-MM-DD' ; None si illisible."""
    s = texte.strip().lower()
    try:
        if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s):
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        if m := re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", s):
            return date(int(m[3]), int(m[2]), int(m[1])).isoformat()
        if m := re.fullmatch(r"(\d{1,2})(?:er)?\s+([a-zéèûô]+)\s+(\d{4})", s):
            if m[2] in MOIS:
                return date(int(m[3]), MOIS[m[2]], int(m[1])).isoformat()
    except ValueError:
        return None
    return None


def _dernier_montant(ligne: str) -> float | None:
    trouves = _MONTANT.findall(_POURCENT.sub(" ", ligne))
    return parse_montant(trouves[-1]) if trouves else None


def _groupements(jetons: list[str], n: int):
    """Découpe `jetons` en `n` nombres consécutifs (« 1 200,00 » = deux jetons, un nombre)."""
    if len(jetons) < n:
        return
    for coupes in combinations(range(1, len(jetons)), n - 1):
        bornes = (0, *coupes, len(jetons))
        groupes = [" ".join(jetons[a:b]) for a, b in zip(bornes, bornes[1:])]
        if all(_GROUPE.fullmatch(g) for g in groupes):
            yield groupes


def _parser_ligne(ligne: str) -> Ligne | None:
    """Lit « description  qté  PU  total » ; la cohérence qté x PU = total lève l'ambiguïté des espaces."""
    brut = _POURCENT.sub(" ", ligne)
    jetons = [j for j in brut.replace("€", " ").split() if j not in {"x", "×", "=", ":"}]
    i = len(jetons)
    while i > 0 and re.fullmatch(r"\d[\d.,]*", jetons[i - 1]):
        i -= 1
    nombres = jetons[i:]
    for debut in range(len(nombres)):
        for q, pu, t in _groupements(nombres[debut:], 3):
            qte, prix, total = parse_montant(q), parse_montant(pu), parse_montant(t)
            if abs(qte * prix - total) <= 0.01:
                desc = " ".join(jetons[: i + debut]).strip(" -•:")
                if desc:
                    return {"description": desc, "quantite": qte, "prix_unitaire": prix, "total": total}
    return None


class RuleExtractor(Extractor):
    name = "rules"

    def extract(self, pdf_path: Path) -> Facture:
        return self.extract_from_text(pdf_text(pdf_path))

    def extract_from_text(self, texte: str) -> Facture:
        texte = texte.replace(" ", " ").replace(" ", " ")
        lignes_texte = [l.strip() for l in texte.splitlines() if l.strip()]

        fournisseur = next((m[1].strip() for l in lignes_texte if (m := _FOURNISSEUR.search(l))), None)
        siret = m[1] if (m := _SIRET.search(texte)) else None
        numero = next((m[1] for p in _NUMERO if (m := p.search(texte))), None)

        m = _DATE_LIBELLE.search(texte)
        brut_date = m[1] if m else (d[0] if (d := re.search(_DATE, texte)) else None)
        iso = parse_date(brut_date) if brut_date else None

        ht = tva = ttc = None
        premiere_ligne_totaux = len(lignes_texte)
        for idx, l in enumerate(lignes_texte):
            if _TTC.search(l):
                cible = "ttc"
            elif _HT.search(l):
                cible = "ht"
            elif _TVA.search(l) and not re.search(r"intracom", l, re.IGNORECASE):
                cible = "tva"
            else:
                continue
            valeur = _dernier_montant(l)
            if valeur is None:  # en-tête de tableau ou mention sans montant
                continue
            premiere_ligne_totaux = min(premiere_ligne_totaux, idx)
            if cible == "ttc" and ttc is None:
                ttc = valeur
            elif cible == "ht" and ht is None:
                ht = valeur
            elif cible == "tva" and tva is None:
                tva = valeur

        if re.search(r"293\s*B", texte):  # TVA non applicable : pas de ligne de TVA
            tva = 0.0
            ht = ht if ht is not None else ttc
            ttc = ttc if ttc is not None else ht

        lignes = [
            p for l in lignes_texte[:premiere_ligne_totaux]
            if not _LIGNE_IGNOREE.search(l) and (p := _parser_ligne(l))
        ]
        return normaliser(
            {
                "fournisseur": fournisseur, "siret": siret, "numero": numero, "date": iso,
                "lignes": lignes, "total_ht": ht, "tva": tva, "total_ttc": ttc,
            }
        )
