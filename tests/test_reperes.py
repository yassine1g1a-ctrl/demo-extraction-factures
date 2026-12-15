import json

from app.reperes import reperes

CHAMPS = ("fournisseur", "siret", "numero", "date", "total_ht", "tva", "total_ttc")


def test_toutes_les_valeurs_sont_retrouvees_sur_les_factures(jeu):
    dossier, verite = jeu
    for v in verite:
        boites = reperes(dossier / v["fichier"], {c: v[c] for c in CHAMPS})
        assert set(boites) == set(CHAMPS), v["fichier"]
        for x0, y0, x1, y1 in boites.values():
            assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1


def test_valeur_absente_du_document(jeu):
    dossier, _ = jeu
    assert "numero" not in reperes(dossier / "facture_01.pdf", {"numero": "N-QUI-N-EXISTE-PAS"})
