"""Agents marketplace add-on: SQLAlchemy SQLite DB, optional Redis, FastAPI routes."""

from apex_backend.addons.marketplace.routes import router

__all__ = ["router"]
