import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from extractors import RuleExtractor


@pytest.fixture
def client(tmp_path):
    app = create_app("sqlite://", extractor=RuleExtractor(), storage_dir=tmp_path / "storage")
    with TestClient(app) as c:
        yield c


def televerser(client, chemin):
    with open(chemin, "rb") as f:
        return client.post("/documents", files={"file": (chemin.name, f, "application/pdf")})


def test_flux_complet(client, jeu):
    dossier, _ = jeu
    r = televerser(client, dossier / "facture_05.pdf")  # total TTC volontairement faux
    assert r.status_code == 201
    doc = r.json()
    assert doc["statut"] == "a_verifier"
    assert [a["code"] for a in doc["anomalies"]] == ["total_incoherent"]
    assert televerser(client, dossier / "facture_01.pdf").json()["statut"] == "auto_valide"

    assert len(client.get("/documents").json()) == 2
    assert [d["id"] for d in client.get("/documents?statut=a_verifier").json()] == [doc["id"]]

    # Correction du TTC : l'anomalie disparaît, l'historique garde l'ancienne valeur.
    ht, tva = doc["donnees"]["total_ht"], doc["donnees"]["tva"]
    r = client.patch(f"/documents/{doc['id']}", json={"champ": "total_ttc", "valeur": f"{ht + tva:.2f}", "auteur": "yassine"})
    assert r.status_code == 200
    maj = r.json()
    assert maj["statut"] == "auto_valide" and maj["anomalies"] == []
    h = maj["historique"][-1]
    assert (h["champ"], h["auteur"], h["ancienne_valeur"]) == ("total_ttc", "yassine", str(doc["donnees"]["total_ttc"]))
    assert h["nouvelle_valeur"] == str(round(ht + tva, 2)) and h["date"]

    r = client.post(f"/documents/{doc['id']}/valider", json={"auteur": "yassine"})
    assert r.json()["valide_humain"] is True and r.json()["valide_par"] == "yassine"
    assert client.get(f"/documents/{doc['id']}").json()["historique"][-1]["champ"] == "validation"

    # Une correction retire la validation humaine.
    r = client.patch(f"/documents/{doc['id']}", json={"champ": "numero", "valeur": "X-1", "auteur": "yassine"})
    assert r.json()["valide_humain"] is False


def test_correction_invalide(client, jeu):
    doc = televerser(client, jeu[0] / "facture_01.pdf").json()
    url = f"/documents/{doc['id']}"
    assert client.patch(url, json={"champ": "lignes", "valeur": "x"}).status_code == 422
    assert client.patch(url, json={"champ": "date", "valeur": "pas une date"}).status_code == 422
    assert client.patch(url, json={"champ": "total_ht", "valeur": "abc"}).status_code == 422
    assert client.patch(url, json={"champ": "date", "valeur": "03/04/2025"}).json()["donnees"]["date"] == "2025-04-03"


def test_siret_invalide_detecte(client, jeu):
    doc = televerser(client, jeu[0] / "facture_11.pdf").json()
    assert "siret_invalide" in [a["code"] for a in doc["anomalies"]]


def test_export_csv(client, jeu):
    televerser(client, jeu[0] / "facture_01.pdf")
    televerser(client, jeu[0] / "facture_05.pdf")
    r = client.get("/documents/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lignes = r.text.strip().split("\n")
    assert lignes[0].startswith("id;fichier;statut") and len(lignes) == 3
    assert "total_incoherent" in lignes[2]


def test_erreurs(client, tmp_path):
    assert client.get("/documents/999").status_code == 404
    r = client.post("/documents", files={"file": ("a.pdf", b"pas un pdf", "application/pdf")})
    assert r.status_code == 400
    faux = tmp_path / "casse.pdf"
    faux.write_bytes(b"%PDF-1.4 corrompu")
    assert televerser(client, faux).status_code == 422
    assert client.get("/documents").json() == []  # rien de stocké en base


def test_ecran_de_controle(client, jeu):
    doc = televerser(client, jeu[0] / "facture_05.pdf").json()
    page = client.get("/")
    assert page.status_code == 200 and "À vérifier" in page.text and doc["donnees"]["fournisseur"] in page.text
    detail = client.get(f"/ui/documents/{doc['id']}")
    assert 'class="champ faux' in detail.text and "Corriger une valeur" in detail.text
    r = client.post(f"/ui/documents/{doc['id']}/corriger", data={"champ": "numero", "valeur": "N-9", "auteur": "ctrl"}, follow_redirects=False)
    assert r.status_code == 303
    r = client.post(f"/ui/documents/{doc['id']}/valider", data={"auteur": "ctrl"}, follow_redirects=False)
    assert r.status_code == 303
    assert client.get(f"/documents/{doc['id']}").json()["valide_humain"] is True
    assert client.get(f"/documents/{doc['id']}/pdf").headers["content-type"] == "application/pdf"


def test_apercu_et_reperes(client, jeu):
    dossier, _ = jeu
    doc = televerser(client, dossier / "facture_05.pdf").json()
    r = client.get(f"/documents/{doc['id']}/apercu.png")
    assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
    page = client.get(f"/ui/documents/{doc['id']}").text
    # chaque champ lu est surligné sur l'aperçu, les trois montants incohérents encadrés
    assert page.count('class="surligne ') == 7 and page.count('class="surligne faux"') == 3
    assert "Total attendu" in page and "Écart" in page


def test_depot_multiple_et_filtres(client, jeu):
    dossier, _ = jeu
    fichiers = [("files", (n, open(dossier / n, "rb"), "application/pdf")) for n in ("facture_01.pdf", "facture_05.pdf")]
    r = client.post("/ui/televerser", files=fichiers, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    accueil = client.get("/").text
    assert "Toutes<b>2</b>" in accueil and "À vérifier<b>1</b>" in accueil
    filtre = client.get("/?statut=a_verifier").text
    assert filtre.count('<tr class="ko">') == 1 and "Total incohérent" in filtre
