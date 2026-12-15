"""Modèles SQLAlchemy et création du moteur (PostgreSQL via DATABASE_URL, SQLite sinon)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, String, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.pool import StaticPool

DEFAULT_URL = "sqlite:///./app.db"


def maintenant() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    fichier: Mapped[str] = mapped_column(String(255))  # nom d'origine
    chemin: Mapped[str] = mapped_column(String(500))  # copie stockée
    extracteur: Mapped[str] = mapped_column(String(20))
    donnees: Mapped[dict[str, Any]] = mapped_column(JSON)  # champs extraits (et corrigés)
    anomalies: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    score: Mapped[float] = mapped_column(Float)
    statut: Mapped[str] = mapped_column(String(20))  # auto_valide | a_verifier
    valide_humain: Mapped[bool] = mapped_column(Boolean, default=False)
    valide_par: Mapped[str | None] = mapped_column(String(100), default=None)
    valide_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    cree_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=maintenant)
    historique: Mapped[list["Modification"]] = relationship(
        back_populates="document", order_by="Modification.id", cascade="all, delete-orphan"
    )


class Modification(Base):
    __tablename__ = "modifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    champ: Mapped[str] = mapped_column(String(50))
    ancienne_valeur: Mapped[str | None] = mapped_column(String(500), default=None)
    nouvelle_valeur: Mapped[str | None] = mapped_column(String(500), default=None)
    auteur: Mapped[str] = mapped_column(String(100))
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=maintenant)
    document: Mapped[Document] = relationship(back_populates="historique")


def make_engine(url: str | None = None) -> Engine:
    url = url or os.environ.get("DATABASE_URL") or DEFAULT_URL
    for prefixe in ("postgres://", "postgresql://"):  # force le pilote psycopg (v3)
        if url.startswith(prefixe):
            url = "postgresql+psycopg://" + url[len(prefixe):]
    options: dict[str, Any] = {}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            options["poolclass"] = StaticPool  # une seule base partagée (tests)
    return create_engine(url, **options)
