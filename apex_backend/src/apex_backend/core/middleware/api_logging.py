"""API Logging Middleware for APEX Backend

This middleware intercepts all API requests and logs detailed information
about the calls, including endpoints, methods, parameters, and responses.
It integrates with the enhanced api_logger module to provide comprehensive
logging capabilities.

Feature Access Tracking:
- NSE_GPT: Chatbot screen (default chat when not OCR or Helpdesk)
- OCR: Image Summary screen (is_image_summary_mode=True)
- MARKETPLACE: Marketplace routes (/marketplace/*)
- HELPDESK: Helpdesk QA (tool_id=helpdesk_qa or hint contains helpdesk)
"""

from __future__ import annotations

import time
import json
from typing import Any, Dict, Optional, Callable
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from apex_backend.core.logging.api_logger import (
    log_api_call,
    log_nsegtp_tab_click,
    log_user_interaction,
    display_in_terminal,
)
from apex_backend.core.audit.database_audit import log_feature_access
from apex_backend.core.logging.structured_logging import get_logger, request_id_var

logger = get_logger("apex.api_middleware")

class APILoggingMiddleware(BaseHTTPMiddleware):
    """Middleware that logs all API requests and responses."""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)
        self.app = app

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """Intercept and log API requests and responses."""
        start_time = time.perf_counter()
        request_id = request_id_var.get(None) or "-"

        # Extract user information from headers or request
        user_id = self._extract_user_id(request)
        endpoint = str(request.url.path)
        method = request.method

        # Log request details
        try:
            # Read request body if it exists
            request_body = await self._get_request_body(request)
        except Exception as e:
            logger.warning(f"Error reading request body: {e}")
            request_body = None

        # Get request headers (sanitize sensitive data)
        headers = self._sanitize_headers(dict(request.headers))

        # Log the request
        logger.info(
            "API Request: %s %s (user: %s, req_id: %s)",
            method,
            endpoint,
            user_id,
            request_id,
            extra={
                "endpoint": endpoint,
                "method": method,
                "user_id": user_id,
                "request_id": request_id,
            }
        )

        try:
            # Process the request
            response = await call_next(request)
        except Exception as e:
            # Log error response
            duration_ms = (time.perf_counter() - start_time) * 1000
            log_api_call(
                endpoint=endpoint,
                method=method,
                params=request_body,
                headers=headers,
                response_status=500,
                user_id=user_id,
                duration_ms=duration_ms,
                error=e,
            )
            raise

        # Calculate duration
        duration_ms = (time.perf_counter() - start_time) * 1000

        # Read response body if it's not too large
        try:
            response_body = await self._get_response_body(response)
        except Exception as e:
            logger.warning(f"Error reading response body: {e}")
            response_body = None

        # Log the complete API call
        log_api_call(
            endpoint=endpoint,
            method=method,
            params=request_body,
            headers=headers,
            response_status=response.status_code,
            response_data=response_body,
            user_id=user_id,
            duration_ms=duration_ms,
        )

        # Check for special cases (like nsegtp tab clicks)
        self._check_special_cases(request, response, user_id, endpoint, method, request_body)

        # Log to structured logger as well
        logger.info(
            "API Response: %s %s %d %dms (user: %s, req_id: %s)",
            method,
            endpoint,
            response.status_code,
            round(duration_ms, 1),
            user_id,
            request_id,
            extra={
                "endpoint": endpoint,
                "method": method,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
                "user_id": user_id,
                "request_id": request_id,
            }
        )

        return response

    def _decode_jwt_user_id(self, token: str) -> Optional[str]:
        """Decode a JWT token to extract the user ID (sub claim).
        
        This function decodes the JWT payload without signature verification,
        allowing us to extract the user_id even if the token is invalid.
        """
        try:
            from apex_backend.addons.auth.jwt_auth import base64_url_decode
            import json
            
            parts = token.split(".")
            if len(parts) != 3:
                return None
            
            # Decode the payload (second part) without signature verification
            try:
                payload_json = base64_url_decode(parts[1])
                payload = json.loads(payload_json)
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                return None
            
            # Try to get user_id from various claims
            user_id = payload.get("sub") or payload.get("user_id") or payload.get("login_id")
            if user_id:
                return str(user_id)
            
        except Exception:
            pass
        return None

    def _extract_user_id(self, request: Request) -> Optional[str]:
        """Extract user ID from request headers or body."""
        # Check headers first
        user_id = request.headers.get("X-User-ID") or request.headers.get("X-Login-ID")

        # Check for JWT or session tokens
        auth_header = request.headers.get("Authorization")
        if auth_header and " " in auth_header:
            token = auth_header.split(" ")[1]
            if len(token) > 10:  # JWT typically has 3 parts
                # Try to decode the JWT to get the actual user ID
                decoded_user_id = self._decode_jwt_user_id(token)
                if decoded_user_id:
                    user_id = decoded_user_id
                else:
                    # Fallback to first part if decoding fails
                    user_id = token.split(".")[0] if "." in token else token[:20]

        # Fallback to checking request body (for POST requests)
        if not user_id and request.method in ("POST", "PUT"):
            try:
                body = request.query_params if request.method == "GET" else request.body()
                if body:
                    try:
                        body_data = json.loads(body)
                        user_id = body_data.get("user") or body_data.get("login_id") or body_data.get("user_id")
                    except (json.JSONDecodeError, AttributeError):
                        pass
            except Exception:
                pass

        # Decode JWT token if user_id looks like a JWT (3 parts separated by dots)
        if user_id and "." in str(user_id) and len(str(user_id).split(".")) == 3:
            decoded_user_id = self._decode_jwt_user_id(str(user_id))
            if decoded_user_id:
                logger.info(f"Decoded JWT user_id from request: {str(user_id)[:30]}... -> {decoded_user_id}")
                user_id = decoded_user_id

        return user_id or "anonymous"

    async def _get_request_body(self, request: Request) -> Optional[Dict[str, Any]]:
        """Read and parse request body."""
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None

        try:
            if request.headers.get("content-type") == "application/json":
                body = await request.json()
                return body
            elif request.headers.get("content-type") == "application/x-www-form-urlencoded":
                return dict(request.query_params)
            else:
                # For other content types, just return the raw body as string
                body = await request.body()
                return {"raw_body": body.decode("utf-8", errors="replace")[:1000]}
        except Exception:
            return None

    async def _get_response_body(self, response: Response) -> Optional[Any]:
        """Read response body for logging."""
        # Don't read response bodies for large responses (e.g., file downloads)
        if response.headers.get("content-length") and int(response.headers.get("content-length", "0")) > 100000:
            return {"truncated": "Response too large to log"}

        try:
            # Read response content - store original body_iterator
            original_iterator = response.body_iterator
            body = b""
            async for chunk in original_iterator:
                body += chunk

            # Restore the body_iterator so the response can still be sent
            # Use an async generator that yields the body twice
            import asyncio
            async def async_iter(items):
                for item in items:
                    yield item
            response.body_iterator = async_iter([body])

            # Parse based on content type
            content_type = response.headers.get("content-type", "")
            if "application/json" in content_type:
                try:
                    return json.loads(body.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    return body.decode("utf-8", errors="replace")[:2000]
            else:
                return body.decode("utf-8", errors="replace")[:2000]
        except Exception:
            return None

    def _sanitize_headers(self, headers: Dict[str, str]) -> Dict[str, str]:
        """Remove sensitive information from headers."""
        sensitive_headers = {
            "authorization",
            "cookie",
            "x-api-key",
            "x-auth-token",
            "proxy-authorization",
            "set-cookie",
        }

        sanitized = {}
        for key, value in headers.items():
            lower_key = key.lower()
            if lower_key in sensitive_headers:
                sanitized[key] = "[REDACTED]"
            else:
                sanitized[key] = value[:200] if len(value) > 200 else value

        return sanitized

    def _check_special_cases(self, request: Request, response: Response, user_id: str,
                            endpoint: str, method: str, request_body: Optional[Dict[str, Any]]) -> None:
        """
        Check for special cases that need additional logging or terminal display.

        Currently handles:
        - nsegtp tab clicks
        - image summary operations
        - helpdesk chatbot interactions
        - marketplace interactions
        - feature access tracking for audit logging
        """
        # Feature access tracking - log top-level feature access
        # Only log once per feature type per request
        feature_logged = False
        
        # Check for OCR feature access (Image Summary screen)
        # Triggered when is_image_summary_mode=True in request body OR tool_id=image_summary in query/body
        is_ocr_access = False
        if request_body and request_body.get("is_image_summary_mode") is True:
            is_ocr_access = True
        elif request_body and request_body.get("tool_id") == "image_summary":
            is_ocr_access = True
        else:
            # Check query parameters for GET requests
            query_params = dict(request.query_params)
            if query_params.get("tool_id") == "image_summary":
                is_ocr_access = True
        
        if is_ocr_access:
            log_feature_access(user_id=user_id, feature_name="OCR")
            feature_logged = True
        
        # Check for Helpdesk QA feature access
        # Triggered when tool_id=helpdesk_qa or hint contains helpdesk
        is_helpdesk_access = False
        if request_body and (request_body.get("tool_id") == "helpdesk_qa" or
                            (request_body.get("hint") and "helpdesk" in request_body.get("hint", "").lower())):
            is_helpdesk_access = True
        else:
            # Check query parameters for GET requests
            query_params = dict(request.query_params)
            if query_params.get("tool_id") == "helpdesk_qa" or \
               (query_params.get("hint") and "helpdesk" in query_params.get("hint", "").lower()):
                is_helpdesk_access = True
        
        if is_helpdesk_access:
            log_feature_access(user_id=user_id, feature_name="HELPDESK")
            feature_logged = True
        
        # Check for Marketplace feature access
        # Triggered when endpoint contains marketplace
        if "marketplace" in endpoint.lower() and not feature_logged:
            log_feature_access(user_id=user_id, feature_name="MARKETPLACE")
            feature_logged = True
        
        # Check for feature access via /conversations endpoint with tool_id parameter
        # This handles GET /conversations?tool_id=X&user=X
        if endpoint == "/conversations" and not feature_logged:
            query_params = dict(request.query_params)
            tool_id = query_params.get("tool_id", "")
            if tool_id == "image_summary":
                log_feature_access(user_id=user_id, feature_name="OCR")
                feature_logged = True
            elif tool_id == "helpdesk_qa":
                log_feature_access(user_id=user_id, feature_name="HELPDESK")
                feature_logged = True
            elif tool_id == "marketplace":
                log_feature_access(user_id=user_id, feature_name="MARKETPLACE")
                feature_logged = True
        
        # Check for NSE_GPT feature access (default chat when not OCR or Helpdesk)
        # This is the default case when user accesses the chatbot screen
        if not feature_logged and ("chat" in endpoint.lower() or "llm" in endpoint.lower()):
            # Only log if not already logged for other features
            log_feature_access(user_id=user_id, feature_name="NSE_GPT")
        
        # Check for nsegtp tab clicks (existing functionality)
        if not feature_logged and ("nsegtp" in endpoint.lower() or (request_body and request_body.get("tab") == "nsegtp")):
            tab_name = request_body.get("tab", "nsegtp") if request_body else "nsegtp"
            params = request_body or {}

            log_nsegtp_tab_click(
                user_id=user_id,
                tab_name=tab_name,
                api_endpoint=endpoint,
                request_method=method,
                params=params,
            )

        # Check for image summary operations (existing functionality)
        elif not feature_logged and "image" in endpoint.lower() and "summary" in endpoint.lower():
            log_user_interaction(
                user_id=user_id,
                action="image_summary_request",
                feature="image_summary",
                metadata={
                    "endpoint": endpoint,
                    "method": method,
                    "params": request_body,
                }
            )

        # Check for helpdesk chatbot interactions (existing functionality)
        elif not feature_logged and "helpdesk" in endpoint.lower() or "chat" in endpoint.lower():
            if request_body and (request_body.get("tool_id") == "helpdesk_qa" or
                                request_body.get("action") == "helpdesk_qa"):
                log_user_interaction(
                    user_id=user_id,
                    action="helpdesk_chatbot_request",
                    feature="helpdesk_chatbot",
                    metadata={
                        "endpoint": endpoint,
                        "method": method,
                        "query": request_body.get("message", "")[:100],
                    }
                )

        # Check for marketplace interactions (existing functionality)
        elif not feature_logged and "marketplace" in endpoint.lower():
            action = "view"
            if method == "POST":
                action = "purchase" if "purchase" in endpoint.lower() else "create"
            elif method == "PUT":
                action = "update"
            elif method == "DELETE":
                action = "delete"

            log_user_interaction(
                user_id=user_id,
                action=f"marketplace_{action}",
                feature="marketplace",
                metadata={
                    "endpoint": endpoint,
                    "method": method,
                    "item_id": request_body.get("item_id") if request_body else None,
                }
            )