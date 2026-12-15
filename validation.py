"""Contrôles de cohérence sur une facture extraite.

Chaque contrôle produit une anomalie (code, champs concernés, message).
Le score est une heuristique simple, pas une probabilité calibrée :
un document n'est `auto_valide` que s'il n'a aucune anomalie.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

TOLERANCE = 0.01
CHAMPS_OBLIGATOIRES = ("fournisseur", "siret", "numero", "date", "total_ht", "tva", "total_ttc")
DATE_MIN = date(2000, 1, 1)

# Pénalité retirée au score pour chaque anomalie (le score est borné à 0).
PENALITES = {
    "champ_manquant": 0.25,
    "total_incoherent": 0.40,
    "lignes_incoherentes": 0.25,
    "ligne_incoherente": 0.10,
    "siret_invalide": 0.30,
    "date_implausible": 0.20,
}


@dataclass(frozen=True)
class Anomalie:
    code: str
    champs: tuple[str, ...]
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "champs": list(self.champs), "message": self.message}


@dataclass
class ResultatValidation:
    score: float
    statut: str  # "auto_valide" ou "a_verifier"
    anomalies: list[Anomalie] = field(default_factory=list)

    @property
    def champs_douteux(self) -> set[str]:
        return {c for a in self.anomalies for c in a.champs}

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "statut": self.statut,
            "anomalies": [a.to_dict() for a in self.anomalies],
        }


def luhn_valide(chiffres: str) -> bool:
    """Contrôle de Luhn (utilisé par l'INSEE pour les SIREN et SIRET)."""
    if not chiffres.isdigit():
        return False
    total = 0
    for i, c in enumerate(reversed(chiffres)):
        n = int(c)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def siret_valide(siret: str | None) -> bool:
    # Exception connue non gérée ici : les établissements de La Poste (SIREN 356 000 000)
    # ont des SIRET qui ne respectent pas Luhn.
    return bool(siret) and len(siret) == 14 and luhn_valide(siret)


def _differe(a: float, b: float) -> bool:
    """Vrai si l'écart dépasse la tolérance (arrondi au centime pour éviter les erreurs de flottants)."""
    return round(abs(a - b), 2) > TOLERANCE


def _manquant(valeur: Any) -> bool:
    return valeur is None or (isinstance(valeur, str) and not valeur.strip())


def _date_plausible(valeur: str, aujourdhui: date) -> bool:
    try:
        d = date.fromisoformat(valeur)
    except ValueError:
        return False
    return DATE_MIN <= d <= aujourdhui + timedelta(days=1)


def valider(facture: dict[str, Any], aujourdhui: date | None = None) -> ResultatValidation:
    aujourdhui = aujourdhui or date.today()
    anomalies: list[Anomalie] = []

    for champ in CHAMPS_OBLIGATOIRES:
        if _manquant(facture.get(champ)):
            anomalies.append(Anomalie("champ_manquant", (champ,), f"Champ obligatoire absent : {champ}."))
    lignes = facture.get("lignes") or []
    if not lignes:
        anomalies.append(Anomalie("champ_manquant", ("lignes",), "Aucune ligne de facture extraite."))

    ht, tva, ttc = (facture.get(k) for k in ("total_ht", "tva", "total_ttc"))
    if None not in (ht, tva, ttc) and _differe(ht + tva, ttc):
        anomalies.append(
            Anomalie(
                "total_incoherent",
                ("total_ht", "tva", "total_ttc"),
                f"HT + TVA = {ht + tva:.2f} mais TTC = {ttc:.2f}.",
            )
        )

    if lignes and ht is not None:
        somme = sum(l.get("total") or 0 for l in lignes)
        if _differe(somme, ht):
            anomalies.append(
                Anomalie(
                    "lignes_incoherentes",
                    ("lignes", "total_ht"),
                    f"La somme des lignes ({somme:.2f}) diffère du total HT ({ht:.2f}).",
                )
            )
    for i, l in enumerate(lignes, start=1):
        q, pu, t = l.get("quantite"), l.get("prix_unitaire"), l.get("total")
        if None in (q, pu, t) or _differe(q * pu, t):
            anomalies.append(Anomalie("ligne_incoherente", ("lignes",), f"Ligne {i} : quantité x prix unitaire différent du total."))

    siret = facture.get("siret")
    if not _manquant(siret) and not siret_valide(siret):
        anomalies.append(Anomalie("siret_invalide", ("siret",), f"SIRET {siret} invalide (14 chiffres, clé de Luhn)."))

    d = facture.get("date")
    if not _manquant(d) and not _date_plausible(d, aujourdhui):
        anomalies.append(Anomalie("date_implausible", ("date",), f"Date {d} invalide ou hors de la période plausible."))

    score = max(0.0, 1.0 - sum(PENALITES[a.code] for a in anomalies))
    statut = "auto_valide" if not anomalies else "a_verifier"
    return ResultatValidation(round(score, 2), statut, anomalies)
