"""Génère 20 factures PDF entièrement fictives et leur vérité terrain.

Tout est inventé : entreprises, personnes, adresses, SIRET (14 chiffres valides au sens de Luhn,
tirés au hasard avec une graine fixe). Les SIREN commencent par 000, un préfixe que l'Insee
n'attribue pas : aucun numéro ne peut correspondre à une vraie entreprise.

Usage : python generate_invoices.py [--out data/invoices] [--truth data/ground_truth.json] [--seed N]
"""

from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from validation import luhn_valide

SEED = 2025
MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
           "septembre", "octobre", "novembre", "décembre"]
CENT = Decimal("0.01")

ENTREPRISES = [
    "Atelier Quenouille SARL", "Brasserie du Vieux Pont SAS", "Studio Nokta SAS", "Menuiserie Valtier SARL",
    "Transports Lacombe-Drouet SAS", "Cabinet Orbigny Conseil SARL", "Imprimerie des Trois Ponts SAS",
    "Élec Montbrison SARL", "Jardins de Marcelaine EURL", "Pixelforge Agency SAS", "Maintenance Veyrac SAS",
    "Éditions Lunaire SAS", "Fromagerie Haut-Sorgues SCOP", "Garage Ribeyre SARL", "Optivia Solutions SAS",
    "Cartographie Alcyon SARL",
]
INDIVIDUELS = ["Inès Marchetti EI", "Karim Beaulieu EI", "Solène Aubertin EI", "Mathis Declercq EI"]
CLIENTS = [
    ("Maison Delcourt SAS", "8 impasse des Tilleuls, 38000 Grenoble"),
    ("Association Les Quatre Vents", "21 rue du Moulin, 42000 Saint-Étienne"),
    ("Hôtel Belle-Rive SARL", "3 quai des Cygnes, 74000 Annecy"),
    ("Librairie Papyrus SAS", "55 rue Sainte-Claire, 69001 Lyon"),
    ("Coopérative Agricole du Val SCOP", "Route des Vignes, 26000 Valence"),
    ("Clinique Vétérinaire Saint-Hubert SELARL", "14 avenue Foch, 73000 Chambéry"),
    ("Mairie de Lavernoux", "Place de la Mairie, 01000 Bourg-en-Bresse"),
    ("Studio Pilates Équilibre EURL", "9 rue Garibaldi, 69003 Lyon"),
]
RUES = ["rue des Lilas", "avenue de la Gare", "chemin des Écoliers", "rue Pasteur", "boulevard des Alpes",
        "rue du Commerce", "allée des Platanes", "rue Victor-Hugo"]
VILLES = [("69007", "Lyon"), ("38000", "Grenoble"), ("42000", "Saint-Étienne"), ("01000", "Bourg-en-Bresse"),
          ("73000", "Chambéry"), ("26000", "Valence")]
# (description, prix unitaire min, max)
PRESTATIONS = [
    ("Maintenance mensuelle", 80, 450), ("Création de maquette", 150, 900), ("Impression affiches A2", 12, 60),
    ("Déplacement et installation", 60, 220), ("Formation, demi-journée", 300, 650), ("Pose de parquet, m²", 35, 90),
    ("Hébergement annuel", 120, 480), ("Fourniture de câbles", 8, 45), ("Audit sur site", 400, 1200),
    ("Livraison express", 25, 140), ("Cartons de 24 bouteilles", 38, 130), ("Réparation de moteur", 200, 1500),
    ("Rédaction de contenu", 90, 350), ("Licence logicielle", 200, 2400), ("Taille de haies", 45, 180),
    ("Relecture et correction", 40, 160),
]
LAYOUTS = "ABCDE"
SPECIAL_ANOMALIE = {5: "total_incoherent", 11: "siret_invalide"}
EXEMPTS = {9, 19}  # TVA non applicable, art. 293 B du CGI (mise en page D, entrepreneurs individuels)
LONGUES = {4: 8, 14: 8, 9: 6}  # nombre de lignes des factures multi-lignes


def d2(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def montant(x: Decimal, style: str) -> str:
    entier, dec = f"{x:,.2f}".split(".")
    sep = {"space": " ", "nbsp": " ", "dot": ".", "plain": ""}[style]
    return f"{entier.replace(',', sep)},{dec}"


def pourcent(r: Decimal) -> str:
    return f"{r:g}".replace(".", ",") + " %"


def date_fr(d: date, style: str) -> str:
    return {
        "slash": d.strftime("%d/%m/%Y"),
        "dot": d.strftime("%d.%m.%Y"),
        "iso": d.isoformat(),
        "lettres": f"{d.day}{'er' if d.day == 1 else ''} {MOIS_FR[d.month - 1]} {d.year}",
    }[style]


def faux_siret(rng: random.Random) -> str:
    corps = "".join(str(rng.randint(0, 9)) for _ in range(13))
    # SIREN forcé en 000... : préfixe que l'Insee n'attribue pas, donc aucune collision possible avec une vraie
    # entreprise. Les 13 tirages sont conservés pour que le reste des factures (montants, dates...) ne change pas.
    corps = "000" + corps[3:]
    return next(corps + str(c) for c in range(10) if luhn_valide(corps + str(c)))


def siret_casse(siret: str) -> str:
    """Change le dernier chiffre pour que la clé de Luhn soit fausse."""
    return siret[:-1] + str((int(siret[-1]) + 3) % 10)


def siret_affiche(siret: str, groupe: bool) -> str:
    return f"{siret[:3]} {siret[3:6]} {siret[6:9]} {siret[9:]}" if groupe else siret


@dataclass
class Ligne:
    description: str
    quantite: Decimal
    pu: Decimal
    taux: Decimal

    @property
    def total(self) -> Decimal:
        return d2(self.quantite * self.pu)


@dataclass
class Facture:
    idx: int
    layout: str
    fournisseur: str
    adresse: str
    siret: str
    client: str
    adresse_client: str
    numero: str
    date: date
    lignes: list[Ligne]
    exempt: bool
    style_montant: str
    style_date: str
    anomalie: str | None = None
    cas_difficiles: list[str] = field(default_factory=list)
    ttc_imprime: Decimal | None = None  # remplace le TTC calculé (erreur volontaire)

    @property
    def total_ht(self) -> Decimal:
        return sum((l.total for l in self.lignes), Decimal("0"))

    @property
    def tva(self) -> Decimal:
        if self.exempt:
            return Decimal("0.00")
        return sum((d2(l.total * l.taux / 100) for l in self.lignes), Decimal("0"))

    @property
    def total_ttc(self) -> Decimal:
        return self.ttc_imprime if self.ttc_imprime is not None else self.total_ht + self.tva

    @property
    def taux_unique(self) -> Decimal:
        return self.lignes[0].taux

    def verite(self) -> dict:
        return {
            "fichier": f"facture_{self.idx:02d}.pdf",
            "mise_en_page": self.layout,
            "fournisseur": self.fournisseur,
            "siret": self.siret,
            "numero": self.numero,
            "date": self.date.isoformat(),
            "lignes": [
                {"description": l.description, "quantite": float(l.quantite),
                 "prix_unitaire": float(l.pu), "total": float(l.total)}
                for l in self.lignes
            ],
            "total_ht": float(self.total_ht),
            "tva": float(self.tva),
            "total_ttc": float(self.total_ttc),
            "anomalie_volontaire": self.anomalie,
            "cas_difficiles": self.cas_difficiles,
        }


def construire(rng: random.Random) -> list[Facture]:
    factures: list[Facture] = []
    entreprises, individuels = list(ENTREPRISES), list(INDIVIDUELS)
    for idx in range(1, 21):
        layout = LAYOUTS[(idx - 1) % 5]
        individuel = layout == "D"
        nom = individuels.pop(0) if individuel else entreprises.pop(0)
        cp, ville = rng.choice(VILLES)
        client, adr_client = rng.choice(CLIENTS)
        exempt = idx in EXEMPTS
        taux_facture = Decimal(rng.choice(["20", "20", "20", "10", "5.5"]))
        lignes = []
        for desc, lo, hi in rng.sample(PRESTATIONS, LONGUES.get(idx, rng.randint(1, 4))):
            q = Decimal(rng.choice([1, 1, 2, 3, 5, 10, 12, 20]))
            pu = Decimal(rng.randint(lo * 100, hi * 100)) / 100
            taux = Decimal(rng.choice(["20", "10", "5.5"])) if layout == "E" else taux_facture
            lignes.append(Ligne(desc, q, d2(pu), taux))
        d = date(2025, 1, 6) + timedelta(days=rng.randint(0, 320))
        numero = {
            "A": f"F-2025-{rng.randint(100, 999):04d}", "B": f"2025/{rng.randint(100, 999):04d}",
            "C": f"FA{d:%y%m%d}", "D": f"2025-{rng.randint(1, 99):03d}",
            "E": f"FAC-2025-{rng.randint(100, 9999):05d}",
        }[layout]
        f = Facture(
            idx=idx, layout=layout, fournisseur=nom,
            adresse=f"{rng.randint(1, 120)} {rng.choice(RUES)}, {cp} {ville}",
            siret=faux_siret(rng), client=client, adresse_client=adr_client, numero=numero, date=d,
            lignes=lignes, exempt=exempt,
            style_montant={"A": "space", "B": "dot", "C": "plain", "D": "nbsp", "E": "space"}[layout],
            style_date={"A": "slash" if idx % 2 else "dot", "B": "lettres", "C": "iso", "D": "slash", "E": "lettres"}[layout],
        )
        if f.style_date == "lettres":
            f.cas_difficiles.append("date_en_lettres")
        if f.total_ht >= 1000 and f.style_montant in {"space", "nbsp", "dot"}:
            f.cas_difficiles.append("milliers_avec_separateur")
        if len(lignes) >= 6:
            f.cas_difficiles.append("facture_multi_lignes")
        if exempt:
            f.cas_difficiles.append("tva_non_applicable_293B")
        if layout == "E":
            f.cas_difficiles.append("taux_de_tva_multiples")
        f.anomalie = SPECIAL_ANOMALIE.get(idx)
        if f.anomalie == "total_incoherent":
            f.ttc_imprime = f.total_ht + f.tva + Decimal("30.00")
        if f.anomalie == "siret_invalide":
            f.siret = siret_casse(f.siret)
        factures.append(f)
    return factures


# --- Rendu ---------------------------------------------------------------------------------

_base = getSampleStyleSheet()["Normal"]
N = ParagraphStyle("n", parent=_base, fontName="Helvetica", fontSize=9.5, leading=13)
R = ParagraphStyle("r", parent=N, alignment=2)
H = ParagraphStyle("h", parent=N, fontName="Helvetica-Bold", fontSize=18, leading=22)
BLANC = ParagraphStyle("b", parent=N, textColor=colors.white, fontName="Helvetica-Bold", fontSize=15, leading=19)


def _email(f: Facture) -> str:
    mot = "".join(c for c in f.fournisseur.lower().split()[0] if c.isalpha())
    return f"contact@{mot}.example"


def _totaux(f: Facture, libelles: tuple[str, str, str], largeur=(4.5 * cm, 3.5 * cm), suffixe="") -> Table:
    m = lambda x: montant(x, f.style_montant) + " €"  # noqa: E731
    if f.exempt:
        rows = [[libelles[2], m(f.total_ttc)]]
    else:
        rows = [[libelles[0], m(f.total_ht)], [libelles[1].format(t=pourcent(f.taux_unique)), m(f.tva)],
                [libelles[2], m(f.total_ttc)]]
    t = Table([[Paragraph(a, R), Paragraph(b + suffixe, R)] for a, b in rows], colWidths=list(largeur), hAlign="RIGHT")
    t.setStyle(TableStyle([("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black)]))
    return t


def _mention_exempt(f: Facture) -> list:
    return [Spacer(1, 8), Paragraph("TVA non applicable, art. 293 B du CGI", N)] if f.exempt else []


def _grille(rows: list[list], widths: list[float], fond=colors.HexColor("#e8e8e8"), grille=True) -> Table:
    t = Table(rows, colWidths=widths, repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), fond), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
             ("FONTSIZE", (0, 0), (-1, -1), 9.5), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    if grille:
        style.append(("GRID", (0, 0), (-1, -1), 0.4, colors.grey))
    t.setStyle(TableStyle(style))
    return t


def _qte(q: Decimal) -> str:
    return f"{q:g}".replace(".", ",")


def layout_a(f: Facture) -> list:
    m = lambda x: montant(x, f.style_montant)  # noqa: E731
    adr = f"<b>{f.fournisseur}</b><br/>{f.adresse}<br/>SIRET : {siret_affiche(f.siret, True)}<br/>{_email(f)}"
    tete = Table([[Paragraph(adr, N), Paragraph(f"<b>FACTURE N° {f.numero}</b><br/>Date : {date_fr(f.date, f.style_date)}", R)]],
                 colWidths=[10 * cm, 7 * cm])
    rows = [["Désignation", "Qté", "PU HT", "Total HT"]] + [
        [l.description, _qte(l.quantite), m(l.pu) + " €", m(l.total) + " €"] for l in f.lignes]
    return [tete, Spacer(1, 20), Paragraph(f"<b>Facturé à :</b> {f.client}<br/>{f.adresse_client}", N), Spacer(1, 16),
            _grille(rows, [8 * cm, 1.8 * cm, 3.3 * cm, 3.9 * cm]), Spacer(1, 12),
            _totaux(f, ("Total HT", "TVA {t}", "Total TTC")), *_mention_exempt(f), Spacer(1, 30),
            Paragraph(f"Paiement à 30 jours. Échéance : {(f.date + timedelta(days=30)).strftime('%d/%m/%Y')}", N)]


def layout_b(f: Facture) -> list:
    m = lambda x: montant(x, f.style_montant)  # noqa: E731
    bandeau = Table([[Paragraph(f.fournisseur, BLANC)]], colWidths=[17 * cm])
    bandeau.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#1f3a5f")),
                                 ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
    rows = [["Description", "Quantité", "Prix unitaire", "Montant HT"]] + [
        [l.description, _qte(l.quantite), m(l.pu), m(l.total)] for l in f.lignes]
    return [bandeau, Spacer(1, 14), Paragraph(f"Facture numéro : {f.numero}<br/>Émise le {date_fr(f.date, f.style_date)}", N),
            Spacer(1, 14), Paragraph(f"Client : {f.client}<br/>{f.adresse_client}", N), Spacer(1, 16),
            _grille(rows, [8 * cm, 2.5 * cm, 3.2 * cm, 3.3 * cm], fond=colors.HexColor("#cfd9e6"), grille=False), Spacer(1, 12),
            _totaux(f, ("Montant HT", "TVA ({t})", "Net à payer TTC")), *_mention_exempt(f), Spacer(1, 60),
            Paragraph(f"{f.fournisseur} - {f.adresse} - SIRET {siret_affiche(f.siret, True)}", N)]


def layout_c(f: Facture) -> list:
    m = lambda x: montant(x, f.style_montant)  # noqa: E731
    tete = Table([[Paragraph("FACTURE", H), Paragraph(f"<b>{f.fournisseur}</b>", R)],
                  [Paragraph(f"n° {f.numero}", N), Paragraph(f.adresse, R)],
                  [Paragraph(f"Date d'émission : {date_fr(f.date, f.style_date)}", N), Paragraph(f"SIRET : {siret_affiche(f.siret, False)}", R)]],
                 colWidths=[8.5 * cm, 8.5 * cm])
    corps = [Paragraph(f"- {l.description} - {_qte(l.quantite)} x {m(l.pu)} € = {m(l.total)} €", N) for l in f.lignes]
    sortie = [Paragraph(f"Sous-total HT : {m(f.total_ht)} €", R), Paragraph(f"TVA {pourcent(f.taux_unique)} : {m(f.tva)} €", R),
              Paragraph(f"<b>Total TTC : {m(f.total_ttc)} €</b>", R)]
    if f.exempt:
        sortie = [Paragraph(f"<b>Total à payer : {m(f.total_ttc)} €</b>", R)]
    return [tete, Spacer(1, 26), Paragraph(f"Destinataire : {f.client}, {f.adresse_client}", N), Spacer(1, 18),
            *corps, Spacer(1, 16), *sortie, *_mention_exempt(f)]


def layout_d(f: Facture) -> list:
    m = lambda x: montant(x, f.style_montant)  # noqa: E731
    rows = [["Prestation", "Qté", "Prix unitaire", "Total"]] + [
        [l.description, _qte(l.quantite), m(l.pu) + " €", m(l.total) + " €"] for l in f.lignes]
    return [Paragraph("Facture", H), Paragraph(f"N° {f.numero}", N), Paragraph(f"Date : {date_fr(f.date, f.style_date)}", N),
            Spacer(1, 14), Paragraph(f"{f.fournisseur}<br/>Entrepreneur individuel<br/>{f.adresse}<br/>SIRET : {siret_affiche(f.siret, True)}", N),
            Spacer(1, 14), Paragraph(f"Client : {f.client}<br/>{f.adresse_client}", N), Spacer(1, 16),
            _grille(rows, [8 * cm, 1.8 * cm, 3.5 * cm, 3.7 * cm], fond=colors.white, grille=False), Spacer(1, 12),
            _totaux(f, ("Total HT", "TVA {t}", "Net à payer")), *_mention_exempt(f)]


def layout_e(f: Facture) -> list:
    m = lambda x: montant(x, f.style_montant)  # noqa: E731
    rows = [["Réf.", "Désignation", "Qté", "PU HT", "TVA", "Total HT"]] + [
        [f"REF-{(f.idx * 7 + i * 13) % 900 + 100}", l.description, _qte(l.quantite), m(l.pu), pourcent(l.taux), m(l.total)]
        for i, l in enumerate(f.lignes)]
    return [Paragraph(f"<b>{f.fournisseur}</b> - {f.adresse}", N),
            Paragraph(f"SIRET {siret_affiche(f.siret, False)}", N), Spacer(1, 10),
            Paragraph(f"<b>FACTURE N° {f.numero}</b>", N), Paragraph(f"Date : {date_fr(f.date, f.style_date)}", N), Spacer(1, 10),
            Paragraph(f"Adressée à {f.client}, {f.adresse_client}", N), Spacer(1, 14),
            _grille(rows, [2 * cm, 6.5 * cm, 1.4 * cm, 2.8 * cm, 1.8 * cm, 2.5 * cm], fond=colors.HexColor("#f2e6c9")), Spacer(1, 12),
            _totaux(f, ("Sous-total HT", "Total TVA", "Total TTC"), largeur=(4 * cm, 3.5 * cm)), *_mention_exempt(f)]


RENDUS = {"A": layout_a, "B": layout_b, "C": layout_c, "D": layout_d, "E": layout_e}


def ecrire_pdf(f: Facture, chemin: Path) -> None:
    doc = SimpleDocTemplate(str(chemin), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm,
                            bottomMargin=2 * cm, title=f"Facture fictive {f.numero}", author="Données fictives")
    doc.build(RENDUS[f.layout](f))


def generer(out: Path, truth: Path, seed: int = SEED) -> list[dict]:
    out.mkdir(parents=True, exist_ok=True)
    verites = []
    for f in construire(random.Random(seed)):
        ecrire_pdf(f, out / f"facture_{f.idx:02d}.pdf")
        verites.append(f.verite())
    truth.parent.mkdir(parents=True, exist_ok=True)
    truth.write_text(json.dumps(verites, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return verites


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    racine = Path(__file__).parent / "data"
    p.add_argument("--out", type=Path, default=racine / "invoices")
    p.add_argument("--truth", type=Path, default=racine / "ground_truth.json")
    p.add_argument("--seed", type=int, default=SEED, help="graine (la démo utilise la valeur par défaut)")
    a = p.parse_args()
    res = generer(a.out, a.truth, a.seed)
    print(f"{len(res)} factures fictives écrites dans {a.out}, vérité terrain dans {a.truth}")
