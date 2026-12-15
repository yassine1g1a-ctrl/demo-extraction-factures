from datetime import date

from validation import luhn_valide, siret_valide, valider

AUJOURDHUI = date(2026, 1, 15)


def facture(**surcharges):
    base = {
        "fournisseur": "Atelier Test SARL", "siret": "00000001800010", "numero": "F-1", "date": "2025-06-01",
        "lignes": [{"description": "Prestation", "quantite": 2.0, "prix_unitaire": 50.0, "total": 100.0}],
        "total_ht": 100.0, "tva": 20.0, "total_ttc": 120.0,
    }
    return {**base, **surcharges}


def codes(f):
    return [a.code for a in valider(f, AUJOURDHUI).anomalies]


def test_luhn():
    assert luhn_valide("79927398713")
    assert not luhn_valide("79927398710")
    assert not luhn_valide("12a4")


def test_siret():
    assert siret_valide("00000001800010")
    assert not siret_valide("00000001800011")  # clé fausse
    assert not siret_valide("0000000180001")  # 13 chiffres
    assert not siret_valide(None)


def test_facture_correcte_est_auto_validee():
    r = valider(facture(), AUJOURDHUI)
    assert r.statut == "auto_valide" and r.score == 1.0 and r.anomalies == []


def test_total_incoherent():
    r = valider(facture(total_ttc=150.0), AUJOURDHUI)
    assert r.statut == "a_verifier"
    assert "total_incoherent" in codes(facture(total_ttc=150.0))
    assert {"total_ht", "tva", "total_ttc"} <= r.champs_douteux


def test_tolerance_du_centime():
    assert codes(facture(total_ttc=120.01)) == []
    assert "total_incoherent" in codes(facture(total_ttc=120.02))


def test_somme_des_lignes():
    f = facture(total_ht=110.0, tva=22.0, total_ttc=132.0)  # totaux cohérents entre eux, mais pas avec les lignes
    assert codes(f) == ["lignes_incoherentes"]


def test_ligne_incoherente():
    f = facture(lignes=[{"description": "x", "quantite": 3.0, "prix_unitaire": 50.0, "total": 100.0}])
    assert "ligne_incoherente" in codes(f)


def test_siret_invalide():
    assert codes(facture(siret="00000001800011")) == ["siret_invalide"]


def test_champs_obligatoires():
    r = valider(facture(numero=None, fournisseur="  ", lignes=[]), AUJOURDHUI)
    assert r.statut == "a_verifier"
    assert {"numero", "fournisseur", "lignes"} <= r.champs_douteux
    assert all(a.code == "champ_manquant" for a in r.anomalies)


def test_dates():
    assert "date_implausible" in codes(facture(date="2030-01-01"))  # futur
    assert "date_implausible" in codes(facture(date="1999-12-31"))
    assert "date_implausible" in codes(facture(date="2025-02-30"))
    assert codes(facture(date="2026-01-16")) == []  # demain toléré (décalage horaire)


def test_tva_non_applicable_est_valide():
    f = facture(tva=0.0, total_ttc=100.0)
    assert valider(f, AUJOURDHUI).statut == "auto_valide"


def test_score_borne_et_decroissant():
    pire = valider(facture(siret="1", date="x", total_ttc=1.0, numero=None), AUJOURDHUI)
    assert 0.0 <= pire.score < valider(facture(siret="1"), AUJOURDHUI).score < 1.0
