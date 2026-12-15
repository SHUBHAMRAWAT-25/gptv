"""Cache control middleware to prevent 304 Not Modified responses for marketplace API."""

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

class CacheControlMiddleware(BaseHTTPMiddleware):
    """Middleware to add Cache-Control headers to prevent caching issues."""

    def __init__(self, app):
        super().__init__(app)

    async def dispatch(self, request: Request, call_next):
        """Add Cache-Control headers to prevent 304 Not Modified responses."""
        response = await call_next(request)

        # Add Cache-Control header to prevent caching for marketplace endpoints
        if request.url.path.startswith("/marketplace") or request.url.path.startswith("/agents"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"

        return response