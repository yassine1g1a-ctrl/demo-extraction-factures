"""Extraction par modèle de langage via l'API Gemini (Google), sortie imposée par un schéma JSON.

Même contrat que LLMExtractor (Anthropic) : même schéma, même consigne, même normalisation.
Seul le fournisseur change, ce qui permet de comparer les deux modèles sur les mêmes factures.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .base import ExtractionError, Extractor, ExtractorUnavailable, Facture, normaliser, pdf_text
from .llm import SYSTEM, TOOL

DEFAULT_MODEL = "gemini-3.5-flash-lite"  # 3.8-flash : surchargé le 15/12/2026
# Codes HTTP passagers (quota par minute, surcharge du modèle) : on réessaie avec une attente croissante.
CODES_PASSAGERS = {408, 429, 500, 503, 504}
ATTENTES = (2, 5, 15)  # secondes avant chaque nouvel essai
DELAI_APPEL_MS = 90_000  # sans délai, un appel resté muet bloquait toute l'évaluation
SCHEMA = TOOL["input_schema"]


class GeminiExtractor(Extractor):
    name = "gemini"

    def __init__(self, api_key: str | None = None, model: str | None = None, client: Any = None,
                 attentes: tuple[float, ...] = ATTENTES, dormir: Any = time.sleep) -> None:
        self.model = model or os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL
        self.attentes = attentes
        self.dormir = dormir
        self.signaler: Any = lambda msg: None  # suivi des nouveaux essais (evaluate.py le branche sur l'écran)
        if client is None:
            api_key = api_key or os.environ.get("GEMINI_API_KEY")
            if not api_key:
                raise ExtractorUnavailable("GEMINI_API_KEY est absente : utilisez le mode 'rules'.")
            from google import genai  # import tardif : les autres modes n'en ont pas besoin

            from google.genai import types

            client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=DELAI_APPEL_MS))
        self.client = client

    def extract(self, pdf_path: Path) -> Facture:
        texte = pdf_text(pdf_path)
        if not texte.strip():
            raise ExtractionError("Aucun texte dans le PDF (document scanné ? l'OCR n'est pas géré).")
        reponse = self._appeler(
            model=self.model,
            contents=f"<facture>\n{texte}\n</facture>",
            config={
                "system_instruction": SYSTEM.replace("Réponds uniquement via l'outil.", "Réponds uniquement en JSON."),
                "response_mime_type": "application/json",
                "response_json_schema": SCHEMA,
                "temperature": 0,
            },
        )
        brut = getattr(reponse, "text", None)
        if not brut:
            raise ExtractionError("Le modèle n'a pas renvoyé de résultat.")
        try:
            donnees = json.loads(brut)
        except json.JSONDecodeError as exc:
            raise ExtractionError(f"Réponse JSON invalide : {exc}") from exc
        if not isinstance(donnees, dict):
            raise ExtractionError("Le modèle n'a pas renvoyé un objet JSON.")
        return normaliser(donnees)

    def _appeler(self, **kwargs: Any) -> Any:
        """Appelle l'API ; réessaie sur les erreurs passagères (429, 500, 503)."""
        essais = len(self.attentes) + 1
        for n, attente in enumerate((*self.attentes, None), 1):
            try:
                return self.client.models.generate_content(**kwargs)
            except Exception as exc:  # le SDK lève google.genai.errors.APIError, qui porte .code
                code = getattr(exc, "code", None)
                delai = "Timeout" in type(exc).__name__  # httpx.ReadTimeout, etc.
                if attente is None or (code not in CODES_PASSAGERS and not delai):
                    raise
                motif = ("délai dépassé" if delai else "modèle surchargé" if code == 503
                         else "quota dépassé" if code == 429 else "erreur serveur")
                self.signaler(f"{motif} ({code or 'timeout'}), essai {n}/{essais} raté, nouvel essai dans {attente} s")
                self.dormir(attente)
