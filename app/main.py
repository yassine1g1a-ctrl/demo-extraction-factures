"""API FastAPI et écran de contrôle (Jinja2)."""

from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Iterator
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from extractors import ExtractionError, Extractor, ExtractorUnavailable, get_extractor

from . import reperes, services
from .db import Base, Document, make_engine

BASE = Path(__file__).parent
TAILLE_MAX = 5 * 1024 * 1024


class CorrectionIn(BaseModel):
    champ: str
    valeur: str | int | float
    auteur: str = "anonyme"


class ValidationIn(BaseModel):
    auteur: str = "anonyme"


def create_app(database_url: str | None = None, extractor: Extractor | None = None,
               storage_dir: Path | None = None) -> FastAPI:
    engine = make_engine(database_url)
    SessionLocal = sessionmaker(engine, expire_on_commit=False)
    stockage = Path(storage_dir or os.environ.get("STORAGE_DIR") or "storage")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        Base.metadata.create_all(engine)
        stockage.mkdir(parents=True, exist_ok=True)
        yield

    app = FastAPI(title="Extraction de factures (démo, données fictives)", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
    templates = Jinja2Templates(directory=BASE / "templates")
    app.state.extractor = extractor

    def session() -> Iterator[Session]:
        with SessionLocal() as s:
            yield s

    def extracteur() -> Extractor:
        if app.state.extractor is None:
            try:
                app.state.extractor = get_extractor()
            except ExtractorUnavailable as e:
                raise HTTPException(503, str(e)) from e
        return app.state.extractor

    def trouver(s: Session, doc_id: int) -> Document:
        doc = s.get(Document, doc_id)
        if doc is None:
            raise HTTPException(404, "Document introuvable")
        return doc

    async def ingerer(fichier: UploadFile, s: Session, ext: Extractor) -> Document:
        contenu = await fichier.read()
        if len(contenu) > TAILLE_MAX:
            raise HTTPException(413, "Fichier trop gros (5 Mo maximum)")
        if not contenu.startswith(b"%PDF"):
            raise HTTPException(400, "Le fichier n'est pas un PDF")
        chemin = stockage / f"{uuid.uuid4().hex}.pdf"
        chemin.write_bytes(contenu)
        try:
            return services.creer_document(s, fichier.filename or "facture.pdf", chemin, ext)
        except ExtractionError as e:
            chemin.unlink(missing_ok=True)
            raise HTTPException(422, str(e)) from e
        except Exception as e:  # PDF corrompu, erreur d'API...
            chemin.unlink(missing_ok=True)
            raise HTTPException(422, f"Extraction impossible : {e}") from e

    # --- API JSON ----------------------------------------------------------------------------

    @app.post("/documents", status_code=201)
    async def televerser(file: UploadFile = File(...), s: Session = Depends(session), ext: Extractor = Depends(extracteur)):
        return services.serialiser(await ingerer(file, s, ext), avec_historique=True)

    @app.get("/documents")
    def liste(statut: str | None = None, s: Session = Depends(session)):
        return [services.serialiser(d) for d in services.lister(s, statut)]

    @app.get("/documents/export.csv")
    def export(s: Session = Depends(session)):
        return Response(services.exporter_csv(services.lister(s)), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="factures.csv"'})

    @app.get("/documents/{doc_id}")
    def detail(doc_id: int, s: Session = Depends(session)):
        return services.serialiser(trouver(s, doc_id), avec_historique=True)

    @app.get("/documents/{doc_id}/pdf")
    def pdf(doc_id: int, s: Session = Depends(session)):
        return FileResponse(trouver(s, doc_id).chemin, media_type="application/pdf")

    @app.get("/documents/{doc_id}/apercu.png")
    def apercu(doc_id: int, s: Session = Depends(session)):
        """Première page en image, pour l'écran de contrôle (le PDF reste disponible via /pdf)."""
        return Response(reperes.apercu_png(trouver(s, doc_id).chemin), media_type="image/png",
                        headers={"Cache-Control": "max-age=3600"})

    @app.patch("/documents/{doc_id}")
    def corriger(doc_id: int, corr: CorrectionIn, s: Session = Depends(session)):
        try:
            doc = services.corriger_champ(s, trouver(s, doc_id), corr.champ, str(corr.valeur), corr.auteur)
        except services.ErreurMetier as e:
            raise HTTPException(422, str(e)) from e
        return services.serialiser(doc, avec_historique=True)

    @app.post("/documents/{doc_id}/valider")
    def valider(doc_id: int, v: ValidationIn, s: Session = Depends(session)):
        return services.serialiser(services.valider_humain(s, trouver(s, doc_id), v.auteur), avec_historique=True)

    # --- Écran de contrôle ----------------------------------------------------------------------

    @app.get("/", include_in_schema=False)
    def accueil(request: Request, s: Session = Depends(session)):
        tous = services.lister(s)
        filtre = request.query_params.get("statut")
        if filtre not in ("auto_valide", "a_verifier"):
            filtre = None
        comptes = {"tous": len(tous), "auto_valide": sum(d.statut == "auto_valide" for d in tous)}
        comptes["a_verifier"] = comptes["tous"] - comptes["auto_valide"]
        docs = [d for d in tous if filtre is None or d.statut == filtre]
        return templates.TemplateResponse(request, "index.html", {
            "docs": docs, "comptes": comptes, "filtre": filtre, "erreur": request.query_params.get("erreur")})

    @app.post("/ui/televerser", include_in_schema=False)
    async def ui_televerser(files: list[UploadFile] = File(...), s: Session = Depends(session),
                            ext: Extractor = Depends(extracteur)):
        """Dépôt sans JavaScript : plusieurs fichiers possibles ; le script de la page passe par l'API."""
        erreurs, dernier = [], None
        for f in files:
            try:
                dernier = await ingerer(f, s, ext)
            except HTTPException as e:
                erreurs.append(f"{f.filename} : {e.detail}")
        if erreurs:
            return RedirectResponse(f"/?erreur={quote(' ; '.join(erreurs))}", status_code=303)
        if len(files) == 1 and dernier is not None:
            return RedirectResponse(f"/ui/documents/{dernier.id}", status_code=303)
        return RedirectResponse("/", status_code=303)

    @app.get("/ui/documents/{doc_id}", include_in_schema=False)
    def ui_detail(request: Request, doc_id: int, s: Session = Depends(session)):
        doc = trouver(s, doc_id)
        douteux = {c for a in doc.anomalies for c in a["champs"]}
        try:
            boites = reperes.reperes(doc.chemin, doc.donnees)
        except Exception:  # aperçu impossible : l'écran reste utilisable sans surlignage
            boites = {}
        return templates.TemplateResponse(request, "detail.html", {
            "doc": doc, "douteux": douteux, "champs": services.CHAMPS_EDITABLES, "boites": boites,
            "maj": request.query_params.get("maj") == "1",
            "erreur": request.query_params.get("erreur")})

    @app.post("/ui/documents/{doc_id}/corriger", include_in_schema=False)
    def ui_corriger(doc_id: int, champ: str = Form(...), valeur: str = Form(...), auteur: str = Form("anonyme"),
                    s: Session = Depends(session)):
        try:
            services.corriger_champ(s, trouver(s, doc_id), champ, valeur, auteur or "anonyme")
        except services.ErreurMetier as e:
            return RedirectResponse(f"/ui/documents/{doc_id}?erreur={quote(str(e))}", status_code=303)
        return RedirectResponse(f"/ui/documents/{doc_id}?maj=1", status_code=303)

    @app.post("/ui/documents/{doc_id}/valider", include_in_schema=False)
    def ui_valider(doc_id: int, auteur: str = Form("anonyme"), s: Session = Depends(session)):
        services.valider_humain(s, trouver(s, doc_id), auteur or "anonyme")
        return RedirectResponse(f"/ui/documents/{doc_id}?maj=1", status_code=303)

    return app


app = create_app()
