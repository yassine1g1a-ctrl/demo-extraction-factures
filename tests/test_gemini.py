import json
from types import SimpleNamespace

import pytest

from extractors import ExtractionError, ExtractorUnavailable, GeminiExtractor, get_extractor
from extractors.gemini import DEFAULT_MODEL, SCHEMA


class FauxGemini:
    """Imite client.models.generate_content ; mémorise les arguments reçus."""

    def __init__(self, texte):
        self.appels = []
        self.models = SimpleNamespace(generate_content=self._generate)
        self._texte = texte

    def _generate(self, **kwargs):
        self.appels.append(kwargs)
        return SimpleNamespace(text=self._texte)


def test_gemini_normalise_la_sortie(pdf_exemple, monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    sortie = {"fournisseur": "X SARL", "siret": "000 000 018 00010", "numero": "1", "date": "2025-01-02",
              "lignes": [{"description": "a", "quantite": 1, "prix_unitaire": 10, "total": 10}],
              "total_ht": 10, "tva": 2, "total_ttc": "12"}
    client = FauxGemini(json.dumps(sortie))
    f = GeminiExtractor(client=client).extract(pdf_exemple)
    assert f["siret"] == "00000001800010" and f["total_ttc"] == 12.0
    appel = client.appels[0]
    assert appel["model"] == DEFAULT_MODEL
    assert appel["config"]["response_mime_type"] == "application/json"
    assert appel["config"]["response_json_schema"] is SCHEMA
    assert "Atelier Quenouille" in appel["contents"]  # texte du PDF transmis


def test_gemini_json_invalide(pdf_exemple):
    with pytest.raises(ExtractionError):
        GeminiExtractor(client=FauxGemini("pas du json")).extract(pdf_exemple)


def test_gemini_modele_configurable(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "autre-modele")
    assert GeminiExtractor(client=FauxGemini("{}")).model == "autre-modele"


def test_gemini_sans_cle(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ExtractorUnavailable):
        GeminiExtractor()


def test_auto_choisit_gemini_si_seule_sa_cle_existe(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "factice")
    pytest.importorskip("google.genai")
    assert isinstance(get_extractor("auto"), GeminiExtractor)


class ErreurAPI(Exception):
    def __init__(self, code):
        super().__init__(f"erreur {code}")
        self.code = code


class GeminiCapricieux(FauxGemini):
    """Échoue `n` fois avec `code`, puis répond."""

    def __init__(self, texte, n, code):
        super().__init__(texte)
        self.restants, self.code = n, code

    def _generate(self, **kwargs):
        if self.restants:
            self.restants -= 1
            raise ErreurAPI(self.code)
        return super()._generate(**kwargs)


def test_gemini_reessaie_si_surcharge(pdf_exemple):
    attentes = []
    client = GeminiCapricieux(json.dumps({"numero": "1"}), n=2, code=503)
    f = GeminiExtractor(client=client, dormir=attentes.append).extract(pdf_exemple)
    assert f["numero"] == "1" and attentes == [2, 5]


def test_gemini_abandonne_apres_les_essais(pdf_exemple):
    client = GeminiCapricieux("{}", n=10, code=503)
    with pytest.raises(ErreurAPI):
        GeminiExtractor(client=client, dormir=lambda s: None).extract(pdf_exemple)


def test_gemini_ne_reessaie_pas_une_erreur_definitive(pdf_exemple):
    attentes = []
    client = GeminiCapricieux("{}", n=1, code=400)
    with pytest.raises(ErreurAPI):
        GeminiExtractor(client=client, dormir=attentes.append).extract(pdf_exemple)
    assert attentes == []


class ReadTimeout(Exception):  # même nom que httpx.ReadTimeout, sans attribut .code
    pass


def test_gemini_reessaie_apres_un_delai_depasse(pdf_exemple):
    class Muet(FauxGemini):
        restants = 1

        def _generate(self, **kwargs):
            if self.restants:
                self.restants -= 1
                raise ReadTimeout("timed out")
            return super()._generate(**kwargs)

    attentes = []
    f = GeminiExtractor(client=Muet(json.dumps({"numero": "1"})), dormir=attentes.append).extract(pdf_exemple)
    assert f["numero"] == "1" and attentes == [2]


def test_schema_precise_le_total_ht_sans_tva():
    """Facture en franchise de TVA : pas de ligne « Total HT », le modèle doit lire « Net à payer »."""
    desc = SCHEMA["properties"]["total_ht"]["description"]
    assert "Net à payer" in desc and "TVA non applicable" in desc
