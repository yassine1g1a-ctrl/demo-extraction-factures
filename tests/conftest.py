import json
from pathlib import Path

import pytest

from generate_invoices import generer


@pytest.fixture(scope="session")
def jeu(tmp_path_factory):
    """20 factures fictives générées dans un dossier temporaire : (dossier, vérité terrain)."""
    base = tmp_path_factory.mktemp("jeu")
    generer(base / "invoices", base / "truth.json")
    return base / "invoices", json.loads((base / "truth.json").read_text(encoding="utf-8"))


@pytest.fixture
def pdf_exemple(jeu) -> Path:
    return jeu[0] / "facture_01.pdf"
