import pytest

from extractors.rules import RuleExtractor, parse_date, parse_montant
from evaluate import champ_correct, CHAMPS


@pytest.mark.parametrize("texte,attendu", [
    ("1234,56", 1234.56), ("1 234,56", 1234.56), ("1 234,56", 1234.56), ("1.234,56", 1234.56),
    ("12 544,80", 12544.80), ("0,5", 0.5), ("300", 300.0),
])
def test_parse_montant(texte, attendu):
    assert parse_montant(texte) == attendu


@pytest.mark.parametrize("texte,attendu", [
    ("12/03/2025", "2025-03-12"), ("12.03.2025", "2025-03-12"), ("2025-03-12", "2025-03-12"),
    ("12 mars 2025", "2025-03-12"), ("1er août 2025", "2025-08-01"), ("30/02/2025", None), ("bientôt", None),
])
def test_parse_date(texte, attendu):
    assert parse_date(texte) == attendu


def test_texte_simple():
    texte = """Atelier Test SARL
SIRET : 000 000 018 00010 FACTURE N° F-2025-0042
Date : 12 mars 2025
Désignation Qté PU HT Total HT
Pose de parquet 3 450,00 € 1 350,00 €
Cartons de 24 bouteilles 1 1 200,00 € 1 200,00 €
Total HT 2 550,00 €
TVA 20 % 510,00 €
Total TTC 3 060,00 €"""
    f = RuleExtractor().extract_from_text(texte)
    assert (f["fournisseur"], f["siret"], f["numero"], f["date"]) == ("Atelier Test SARL", "00000001800010", "F-2025-0042", "2025-03-12")
    assert (f["total_ht"], f["tva"], f["total_ttc"]) == (2550.0, 510.0, 3060.0)
    # « 3 450,00 » est ambigu (3 x 450 ou 3450) : la cohérence quantité x PU = total tranche.
    assert [(l["quantite"], l["prix_unitaire"], l["total"]) for l in f["lignes"]] == [(3.0, 450.0, 1350.0), (1.0, 1200.0, 1200.0)]


def test_tva_non_applicable():
    f = RuleExtractor().extract_from_text("Inès Test EI\nFacture n° 2025-001\nNet à payer 500,00 €\nTVA non applicable, art. 293 B du CGI")
    assert (f["total_ht"], f["tva"], f["total_ttc"]) == (500.0, 0.0, 500.0)


def test_champs_absents_donnent_none():
    f = RuleExtractor().extract_from_text("Un texte sans rien de reconnaissable")
    assert f["siret"] is None and f["total_ttc"] is None and f["lignes"] == []


def test_les_20_factures_generees(jeu):
    """Régression : sur le jeu fictif (celui pour lequel les règles ont été écrites), tous les champs sont lus."""
    dossier, verites = jeu
    ext = RuleExtractor()
    for v in verites:
        extrait = ext.extract(dossier / v["fichier"])
        faux = [c for c in CHAMPS if not champ_correct(c, extrait, v)]
        assert not faux, f"{v['fichier']} : {faux}"


@pytest.mark.parametrize("texte", [
    "Maison Test SARL\nInvoice No. 2025-77\nInvoice date: 04/05/2025\nSubtotal 200,00 EUR\nVAT 20% 40,00 EUR\nTotal due 240,00 EUR",
    "Boulangerie Test SARL\nFacture 2025-12\nMontant à régler TTC : 12,60 €",
])
def test_format_inconnu_finit_en_controle(texte):
    """Libellés non prévus : les champs manquent, la validation envoie le document en contrôle."""
    from validation import valider

    assert valider(RuleExtractor().extract_from_text(texte)).statut == "a_verifier"
