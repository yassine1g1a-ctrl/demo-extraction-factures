from types import SimpleNamespace

import pytest

from extractors import ExtractorUnavailable, LLMExtractor, RuleExtractor, get_extractor
from extractors.llm import DEFAULT_MODEL, TOOL_NAME


class FauxClient:
    """Imite client.messages.create ; mémorise les arguments reçus."""

    def __init__(self, entree):
        self.appels = []
        self.messages = SimpleNamespace(create=self._create)
        self._entree = entree

    def _create(self, **kwargs):
        self.appels.append(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", name=TOOL_NAME, input=self._entree)])


def test_llm_normalise_la_sortie(pdf_exemple, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    client = FauxClient({"fournisseur": "X SARL", "siret": "000 000 018 00010", "numero": "1", "date": "2025-01-02",
                         "lignes": [{"description": "a", "quantite": 1, "prix_unitaire": 10, "total": 10}],
                         "total_ht": 10, "tva": 2, "total_ttc": "12"})
    f = LLMExtractor(client=client).extract(pdf_exemple)
    assert f["siret"] == "00000001800010" and f["total_ttc"] == 12.0
    appel = client.appels[0]
    assert appel["model"] == DEFAULT_MODEL
    assert appel["tool_choice"] == {"type": "tool", "name": TOOL_NAME}
    assert "Atelier Quenouille" in appel["messages"][0]["content"]  # texte du PDF transmis


def test_modele_configurable(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_MODEL", "autre-modele")
    assert LLMExtractor(client=FauxClient({})).model == "autre-modele"


def test_llm_sans_cle(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ExtractorUnavailable):
        LLMExtractor()


def test_selection_de_l_extracteur(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("EXTRACTOR", raising=False)
    assert isinstance(get_extractor(), RuleExtractor)  # défaut : règles
    assert isinstance(get_extractor("auto"), RuleExtractor)  # pas de clé -> règles
    with pytest.raises(ExtractorUnavailable):
        get_extractor("llm")
    with pytest.raises(ValueError):
        get_extractor("inconnu")
