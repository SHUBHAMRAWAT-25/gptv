"""Agents marketplace add-on: SQLAlchemy SQLite DB, optional Redis, FastAPI routes."""

from app.features.marketplace.routes import router

__all__ = ["router"]
