#!/usr/bin/env python3
"""Print a short-lived HS256 JWT compatible with apex_backend.addons.auth.jwt_auth (local testing).

Example:
  python scripts/mint_apex_jwt.py
  python scripts/mint_apex_jwt.py --sub alice
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import time

# Ensure coding_assistant is on path
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _b64url(data: bytes) -> str:
    return base64.b64encode(data).decode().replace("+", "-").replace("/", "_").rstrip("=")


def main() -> None:
    p = argparse.ArgumentParser(description="Mint JWT for APEX backend Bearer auth")
    p.add_argument("--sub", default="testuser", help="JWT sub claim")
    args = p.parse_args()

    secret = os.environ.get("APEX_JWT_SECRET", "a-string-secret-at-least-256-bits-long")
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": args.sub,
        "aud": "apex",
        "iss": "apex",
        "iat": now,
        "nbf": now,
        "exp": now + 30,
        "jti": f"mint-{now}",
        "permissions": [],
    }
    h = _b64url(json.dumps(header, separators=(",", ":")).encode())
    pl = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode(), f"{h}.{pl}".encode(), hashlib.sha256).digest()
    s = _b64url(sig)
    print(f"{h}.{pl}.{s}")


if __name__ == "__main__":
    main()
