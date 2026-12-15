"""Logique métier : création, correction, validation et export des documents."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from extractors import Extractor
from extractors.rules import parse_date, parse_montant
from validation import valider

from .db import Document, Modification, maintenant

CHAMPS_MONTANTS = ("total_ht", "tva", "total_ttc")
CHAMPS_EDITABLES = ("fournisseur", "siret", "numero", "date", *CHAMPS_MONTANTS)


class ErreurMetier(ValueError):
    pass


def appliquer_validation(doc: Document) -> None:
    res = valider(doc.donnees)
    doc.score, doc.statut = res.score, res.statut
    doc.anomalies = [a.to_dict() for a in res.anomalies]


def creer_document(session: Session, nom: str, chemin: Path, extracteur: Extractor) -> Document:
    donnees = extracteur.extract(chemin)
    doc = Document(fichier=nom, chemin=str(chemin), extracteur=extracteur.name, donnees=dict(donnees))
    appliquer_validation(doc)
    session.add(doc)
    session.commit()
    return doc


def _convertir(champ: str, valeur: str) -> Any:
    valeur = valeur.strip()
    if not valeur:
        return None
    try:
        if champ in CHAMPS_MONTANTS:
            return parse_montant(valeur)
    except ValueError as e:
        raise ErreurMetier(f"Montant illisible : {valeur!r}") from e
    if champ == "date":
        iso = parse_date(valeur)
        if iso is None:
            raise ErreurMetier(f"Date illisible : {valeur!r} (formats : AAAA-MM-JJ ou JJ/MM/AAAA)")
        return iso
    if champ == "siret":
        return "".join(c for c in valeur if c.isdigit()) or None
    return valeur


def corriger_champ(session: Session, doc: Document, champ: str, valeur: str, auteur: str) -> Document:
    if champ not in CHAMPS_EDITABLES:
        raise ErreurMetier(f"Champ non modifiable : {champ}. Champs possibles : {', '.join(CHAMPS_EDITABLES)}.")
    ancienne = doc.donnees.get(champ)
    nouvelle = _convertir(champ, valeur)
    if nouvelle == ancienne:
        return doc
    doc.donnees = {**doc.donnees, champ: nouvelle}  # nouvelle instance : SQLAlchemy détecte le changement
    doc.historique.append(
        Modification(
            champ=champ,
            ancienne_valeur=None if ancienne is None else str(ancienne),
            nouvelle_valeur=None if nouvelle is None else str(nouvelle),
            auteur=auteur,
        )
    )
    doc.valide_humain, doc.valide_par, doc.valide_le = False, None, None  # à revalider après correction
    appliquer_validation(doc)
    session.commit()
    return doc


def valider_humain(session: Session, doc: Document, auteur: str) -> Document:
    doc.valide_humain, doc.valide_par, doc.valide_le = True, auteur, maintenant()
    doc.historique.append(
        Modification(champ="validation", ancienne_valeur=doc.statut, nouvelle_valeur="valide", auteur=auteur)
    )
    session.commit()
    return doc


def lister(session: Session, statut: str | None = None) -> list[Document]:
    requete = select(Document).order_by(Document.id)
    if statut:
        requete = requete.where(Document.statut == statut)
    return list(session.scalars(requete))


def serialiser(doc: Document, avec_historique: bool = False) -> dict[str, Any]:
    out = {
        "id": doc.id,
        "fichier": doc.fichier,
        "extracteur": doc.extracteur,
        "donnees": doc.donnees,
        "anomalies": doc.anomalies,
        "score": doc.score,
        "statut": doc.statut,
        "valide_humain": doc.valide_humain,
        "valide_par": doc.valide_par,
        "valide_le": doc.valide_le.isoformat() if doc.valide_le else None,
        "cree_le": doc.cree_le.isoformat(),
    }
    if avec_historique:
        out["historique"] = [
            {"champ": m.champ, "ancienne_valeur": m.ancienne_valeur, "nouvelle_valeur": m.nouvelle_valeur,
             "auteur": m.auteur, "date": m.date.isoformat()}
            for m in doc.historique
        ]
    return out


def exporter_csv(docs: list[Document]) -> str:
    """CSV séparé par des points-virgules (ouverture directe dans Excel en français), décimales en points."""
    sortie = io.StringIO()
    w = csv.writer(sortie, delimiter=";", lineterminator="\n")
    w.writerow(["id", "fichier", "statut", "valide_humain", "score", "fournisseur", "siret", "numero",
                "date", "total_ht", "tva", "total_ttc", "anomalies"])
    for d in docs:
        x = d.donnees
        w.writerow([d.id, d.fichier, d.statut, int(d.valide_humain), d.score, x.get("fournisseur"), x.get("siret"),
                    x.get("numero"), x.get("date"), x.get("total_ht"), x.get("tva"), x.get("total_ttc"),
                    ",".join(a["code"] for a in d.anomalies)])
    return sortie.getvalue()
