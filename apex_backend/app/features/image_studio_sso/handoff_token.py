"""Signed one-time tokens for the Image Studio hand-off.

The format must match the Studio's ``studio/auth/handoff.py``: itsdangerous
URLSafeTimedSerializer, salt TOKEN_SALT, payload {"v": 1, "n": <nonce of 16-64 chars>}.
The Studio enforces the 60 second age and single use.
"""

from __future__ import annotations

import secrets

from itsdangerous import URLSafeTimedSerializer

TOKEN_SALT = "apex-image-studio-handoff"
TOKEN_VERSION = 1


def make_token(secret: str) -> str:
    nonce = secrets.token_urlsafe(24)  # 32 characters
    return URLSafeTimedSerializer(secret, salt=TOKEN_SALT).dumps({"v": TOKEN_VERSION, "n": nonce})


def launch_url(handoff_url: str, secret: str) -> str:
    sep = "&" if "?" in handoff_url else "?"
    return f"{handoff_url}{sep}t={make_token(secret)}"
