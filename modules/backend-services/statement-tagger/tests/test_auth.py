"""Fail-closed auth regression tests.

The previous auth module silently accepted all requests when ``INTERNAL_SECRET``
was unset on any host outside Railway. These tests pin the new contract:

1. Secret missing + no dev flag  → refuse to boot (``RuntimeError`` at import).
2. Secret missing + ``ALLOW_UNAUTHENTICATED=1`` → boot, ``require_handshake`` no-ops.
3. Secret present → enforce on every call.
"""
import asyncio
import importlib
import sys
import time
from types import SimpleNamespace

import jwt
import pytest
from fastapi import HTTPException


SECRET_ENV_VARS = ("SHARED_SECRET_KEY", "PYTHON_WORKER_API_KEY", "ALLOW_UNAUTHENTICATED")
TEST_SHARED_SECRET = "right-answer-right-answer-right-answer!"  # 40 bytes; >= 32 silences PyJWT warning


def _fake_request(path: str = "/process-multi"):
    """Minimal stand-in for fastapi.Request — only `.url.path` is read."""
    return SimpleNamespace(url=SimpleNamespace(path=path))


def _reload_auth(monkeypatch, **env):
    for key in SECRET_ENV_VARS:
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    sys.modules.pop("auth", None)
    return importlib.import_module("auth")


def test_refuses_to_boot_when_secret_missing(monkeypatch):
    for key in SECRET_ENV_VARS:
        monkeypatch.delenv(key, raising=False)
    sys.modules.pop("auth", None)
    with pytest.raises(RuntimeError, match="SHARED_SECRET_KEY"):
        importlib.import_module("auth")


def test_dev_override_allows_boot_without_secret(monkeypatch, capsys):
    auth = _reload_auth(monkeypatch, ALLOW_UNAUTHENTICATED="1")
    assert auth.INTERNAL_SECRET is None
    captured = capsys.readouterr()
    assert "ALLOW_UNAUTHENTICATED" in captured.out
    # Dev mode: handshake is a no-op regardless of what the caller sends.
    asyncio.run(auth.require_handshake(_fake_request(), x_internal_secret=None))
    asyncio.run(auth.require_handshake(_fake_request(), x_internal_secret="anything"))


def test_handshake_enforced_when_secret_set(monkeypatch):
    auth = _reload_auth(monkeypatch, SHARED_SECRET_KEY=TEST_SHARED_SECRET)
    asyncio.run(auth.require_handshake(_fake_request(), x_internal_secret=TEST_SHARED_SECRET))

    with pytest.raises(HTTPException) as exc:
        asyncio.run(auth.require_handshake(_fake_request(), x_internal_secret="wrong-wrong-wrong-wrong-wrong-wrong-wrong"))
    assert exc.value.status_code == 403

    with pytest.raises(HTTPException) as exc:
        asyncio.run(auth.require_handshake(_fake_request(), x_internal_secret=None))
    assert exc.value.status_code == 403


def test_jwt_accepted_when_endpoint_matches(monkeypatch):
    auth = _reload_auth(monkeypatch, SHARED_SECRET_KEY=TEST_SHARED_SECRET)
    token = jwt.encode(
        {"endpoint": "/process-multi", "exp": int(time.time()) + 60},
        TEST_SHARED_SECRET,
        algorithm="HS256",
    )
    asyncio.run(
        auth.require_handshake(_fake_request("/process-multi"), x_internal_secret=token)
    )


def test_jwt_rejected_on_endpoint_mismatch(monkeypatch):
    auth = _reload_auth(monkeypatch, SHARED_SECRET_KEY=TEST_SHARED_SECRET)
    token = jwt.encode(
        {"endpoint": "/other-endpoint", "exp": int(time.time()) + 60},
        TEST_SHARED_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            auth.require_handshake(_fake_request("/process-multi"), x_internal_secret=token)
        )
    assert exc.value.status_code == 403


def test_jwt_rejected_when_expired(monkeypatch):
    auth = _reload_auth(monkeypatch, SHARED_SECRET_KEY=TEST_SHARED_SECRET)
    token = jwt.encode(
        {"endpoint": "/process-multi", "exp": int(time.time()) - 1},
        TEST_SHARED_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            auth.require_handshake(_fake_request("/process-multi"), x_internal_secret=token)
        )
    assert exc.value.status_code == 403


def test_jwt_rejected_when_endpoint_claim_missing(monkeypatch):
    auth = _reload_auth(monkeypatch, SHARED_SECRET_KEY=TEST_SHARED_SECRET)
    token = jwt.encode(
        {"exp": int(time.time()) + 60},
        TEST_SHARED_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            auth.require_handshake(_fake_request("/process-multi"), x_internal_secret=token)
        )
    assert exc.value.status_code == 403


def test_python_worker_api_key_is_honored(monkeypatch):
    """Back-compat: the older env var name still works."""
    auth = _reload_auth(monkeypatch, PYTHON_WORKER_API_KEY=TEST_SHARED_SECRET)
    assert auth.INTERNAL_SECRET == TEST_SHARED_SECRET
    asyncio.run(auth.require_handshake(_fake_request(), x_internal_secret=TEST_SHARED_SECRET))
