"""Évalue un extracteur sur les 20 factures fictives en le comparant à la vérité terrain.

Usage : python evaluate.py [--extractor rules|llm|gemini|auto] [--invoices data/invoices] [--truth data/ground_truth.json]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from extractors import get_extractor
from validation import valider

RACINE = Path(__file__).parent
CHAMPS = ("fournisseur", "siret", "numero", "date", "lignes", "total_ht", "tva", "total_ttc")
# anomalie volontaire -> code que la validation doit produire
CODE_ATTENDU = {"total_incoherent": "total_incoherent", "siret_invalide": "siret_invalide"}


def _norm(s: str | None) -> str:
    return " ".join((s or "").casefold().split())


def champ_correct(champ: str, extrait: dict, verite: dict) -> bool:
    a, b = extrait.get(champ), verite[champ]
    if champ in ("total_ht", "tva", "total_ttc"):
        return a is not None and abs(a - b) <= 0.005
    if champ == "lignes":
        if len(a or []) != len(b):
            return False
        return all(
            None not in (x["quantite"], x["prix_unitaire"], x["total"])
            and abs(x["quantite"] - y["quantite"]) <= 0.005
            and abs(x["prix_unitaire"] - y["prix_unitaire"]) <= 0.005
            and abs(x["total"] - y["total"]) <= 0.005
            and (_norm(y["description"]) in _norm(x["description"]) or _norm(x["description"]) in _norm(y["description"]))
            for x, y in zip(a, b)
        )
    return _norm(a) == _norm(b)


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:5.1f} %  ({n}/{d})" if d else "n/a"


def _suivi(msg: str) -> None:
    """Suivi en direct sur la sortie d'erreur : le rapport (sortie standard) reste propre."""
    print(msg, file=sys.stderr, flush=True)


def _barre(fait: int, total: int, largeur: int = 20) -> str:
    plein = round(largeur * fait / total) if total else largeur
    return "[" + "#" * plein + "." * (largeur - plein) + f"] {fait:>2}/{total} ({100 * fait // total if total else 100:>3} %)"


def _duree(s: float) -> str:
    return f"{int(s // 60)} min {int(s % 60):02d} s" if s >= 60 else f"{s:.1f} s"


def _erreur_courte(e: Exception) -> str:
    code = getattr(e, "code", None)
    texte = str(e).splitlines()[0] if str(e) else type(e).__name__
    if code == 503:
        return "503 : modèle surchargé chez le fournisseur"
    if code == 429:
        return "429 : quota dépassé"
    return (f"{code} : " if code else "") + texte[:120]


def evaluer(extracteur_nom: str | None, dossier: Path, verite_path: Path) -> dict:
    extracteur = get_extractor(extracteur_nom)
    if hasattr(extracteur, "signaler"):
        extracteur.signaler = lambda msg: _suivi(f"      ... {msg}")
    verites = json.loads(verite_path.read_text(encoding="utf-8"))
    n = len(verites)
    modele = getattr(extracteur, "model", None)
    _suivi(f"Extracteur : {extracteur.name}" + (f"  |  modèle : {modele}" if modele else "") + f"  |  {n} factures")
    par_champ = {c: 0 for c in CHAMPS}
    docs = []
    debut = time.monotonic()
    echecs = 0
    for i, v in enumerate(verites, 1):
        t0 = time.monotonic()
        _suivi(f"   -> {v['fichier']} : envoi à l'extracteur...")
        try:
            ext = extracteur.extract(dossier / v["fichier"])
            erreur = None
        except Exception as e:  # une erreur d'extraction compte comme document envoyé en contrôle
            erreur = _erreur_courte(e)
            echecs += 1
            print(f"  ! {v['fichier']} : échec d'extraction ({erreur})")
            ext = {"lignes": []}
        res = valider(ext)
        ok = {c: champ_correct(c, ext, v) for c in CHAMPS}
        ecoule = time.monotonic() - debut
        reste = ecoule / i * (n - i)
        etat = f"ÉCHEC ({erreur})" if erreur else f"OK, {sum(ok.values())}/{len(CHAMPS)} champs justes, statut {res.statut}"
        _suivi(f"{_barre(i, n)}  {v['fichier']} : {etat}  [{_duree(time.monotonic() - t0)}"
               + (f", reste ~{_duree(reste)}]" if i < n else "]"))
        for c, b in ok.items():
            par_champ[c] += b
        docs.append({"fichier": v["fichier"], "statut": res.statut, "codes": [a.code for a in res.anomalies],
                     "ok": ok, "anomalie_volontaire": v["anomalie_volontaire"]})
    _suivi(f"Terminé en {_duree(time.monotonic() - debut)} : {n - echecs}/{n} extraites, {echecs} échec(s).")
    return {"extracteur": extracteur.name, "n": len(verites), "par_champ": par_champ, "docs": docs}


def afficher(r: dict) -> None:
    n, docs = r["n"], r["docs"]
    total_champs = n * len(CHAMPS)
    corrects = sum(r["par_champ"].values())
    auto = [d for d in docs if d["statut"] == "auto_valide"]
    controle = [d for d in docs if d["statut"] == "a_verifier"]
    auto_faux = [d for d in auto if not all(d["ok"].values())]
    volontaires = [d for d in docs if d["anomalie_volontaire"]]
    detectees = [d for d in volontaires if CODE_ATTENDU[d["anomalie_volontaire"]] in d["codes"]]
    sains = [d for d in docs if not d["anomalie_volontaire"]]
    faux_positifs = [d for d in sains if d["statut"] == "a_verifier"]
    parfaits = [d for d in docs if all(d["ok"].values())]

    print(f"\nExtracteur : {r['extracteur']}  |  {n} factures fictives\n")
    print("Champs corrects, par champ")
    for c in CHAMPS:
        print(f"  {c:<12} {pct(r['par_champ'][c], n)}")
    print("\nSynthèse")
    rows = [
        ("Champs corrects (tous champs)", pct(corrects, total_champs)),
        ("Documents entièrement corrects", pct(len(parfaits), n)),
        ("Documents validés automatiquement", pct(len(auto), n)),
        ("Documents envoyés en contrôle", pct(len(controle), n)),
        ("Auto-validés avec au moins une erreur", pct(len(auto_faux), len(auto))),
        ("Anomalies volontaires détectées", pct(len(detectees), len(volontaires))),
        ("Factures saines envoyées en contrôle", pct(len(faux_positifs), len(sains))),
    ]
    for k, v in rows:
        print(f"  {k:<42} {v}")
    print("\nDétail des documents avec au moins un champ faux")
    for d in docs:
        faux = [c for c, b in d["ok"].items() if not b]
        if faux:
            print(f"  {d['fichier']}  statut={d['statut']:<11} champs faux : {', '.join(faux)}")
    if auto_faux:
        print("\nATTENTION : ces documents ont été validés automatiquement alors qu'ils contiennent une erreur :",
              ", ".join(d["fichier"] for d in auto_faux))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--extractor", default="rules")
    p.add_argument("--invoices", type=Path, default=RACINE / "data" / "invoices")
    p.add_argument("--truth", type=Path, default=RACINE / "data" / "ground_truth.json")
    a = p.parse_args()
    afficher(evaluer(a.extractor, a.invoices, a.truth))
