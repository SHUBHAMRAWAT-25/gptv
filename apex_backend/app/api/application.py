"""Application factory (lazy import avoids import side-effects in smoke tests)."""


def create_app():
    """Return the configured FastAPI app."""
    from app.main import app

    return app


def get_lifespan():
    from app.main import _lifespan

    return _lifespan


def get_allowed_origins():
    from app.main import _get_allowed_origins

    return _get_allowed_origins()