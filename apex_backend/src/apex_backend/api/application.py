"""Application factory (lazy import avoids import side-effects in smoke tests)."""


def create_app():
    """Return the configured FastAPI app."""
    from apex_backend.main import app

    return app


def get_lifespan():
    from apex_backend.main import _lifespan

    return _lifespan


def get_allowed_origins():
    from apex_backend.main import _get_allowed_origins

    return _get_allowed_origins()