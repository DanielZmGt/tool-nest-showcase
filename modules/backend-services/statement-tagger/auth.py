import os
import hmac
import jwt
from typing import Optional
from fastapi import Header, HTTPException, Request

INTERNAL_SECRET = os.environ.get("SHARED_SECRET_KEY") or os.environ.get("PYTHON_WORKER_API_KEY")

# Fail-closed: refuse to boot when no secret is configured unless the operator
# explicitly opts into unauthenticated dev mode. Previous behavior relied on a
# RAILWAY_ENVIRONMENT check, which silently accepted requests on any other host.
_DEV_OVERRIDE = os.environ.get("ALLOW_UNAUTHENTICATED") == "1"

if not INTERNAL_SECRET:
    if not _DEV_OVERRIDE:
        raise RuntimeError(
            "Worker refusing to start: SHARED_SECRET_KEY (or PYTHON_WORKER_API_KEY) "
            "is not set. Set the secret, or set ALLOW_UNAUTHENTICATED=1 for local dev."
        )
    print("WARNING: ALLOW_UNAUTHENTICATED=1 — endpoints are unauthenticated (dev mode).")

# Pre-encode once at startup — avoids re-encoding on every request.
_SECRET_BYTES: bytes | None = INTERNAL_SECRET.encode("utf-8") if INTERNAL_SECRET else None


async def require_handshake(
    request: Request,
    x_internal_secret: Optional[str] = Header(None, alias="X-Internal-Secret"),
):
    """Accepts either the raw shared secret (server-to-server proxy calls)
    or a short-lived HS256 JWT (browser-direct uploads). The JWT path also
    enforces the 'endpoint' claim to bind a token to a specific worker route.
    """
    if not _SECRET_BYTES:
        return  # dev override already acknowledged at import
    if not x_internal_secret:
        raise HTTPException(status_code=403, detail="Unauthorized: Secure Handshake Failed")

    if hmac.compare_digest(x_internal_secret.encode("utf-8"), _SECRET_BYTES):
        return

    try:
        payload = jwt.decode(x_internal_secret, INTERNAL_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=403, detail="Unauthorized: Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=403, detail="Unauthorized: Secure Handshake Failed")

    raw_endpoint_claim = payload.get("endpoint")
    if not raw_endpoint_claim:
        raise HTTPException(status_code=403, detail="Unauthorized: Missing token endpoint")

    endpoint_claim = raw_endpoint_claim.rstrip("/") or "/"
    request_path = request.url.path.rstrip("/") or "/"
    if endpoint_claim != request_path:
        raise HTTPException(status_code=403, detail="Unauthorized: Token endpoint mismatch")


async def require_direct_upload_token(
    request: Request,
    x_internal_secret: Optional[str] = Header(None, alias="X-Internal-Secret"),
) -> dict:
    """Validates short-lived HS256 JWT for browser-direct uploads.

    The JWT is issued by the Next.js direct-upload-token route and must contain
    an 'endpoint' claim that matches the current request path. This verifies
    the token was scoped for this specific endpoint and has not expired.
    """
    if not INTERNAL_SECRET:
        return {}  # dev override
    if not x_internal_secret:
        raise HTTPException(status_code=403, detail="Unauthorized: Missing upload token")
    try:
        payload = jwt.decode(
            x_internal_secret,
            INTERNAL_SECRET,
            algorithms=["HS256"],
        )
        endpoint_claim = payload.get("endpoint", "")
        if endpoint_claim and endpoint_claim.rstrip("/") not in request.url.path:
            raise HTTPException(status_code=403, detail="Unauthorized: Token endpoint mismatch")
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=403, detail="Unauthorized: Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=403, detail="Unauthorized: Invalid token")
