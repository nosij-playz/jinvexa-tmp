"""HS256 JWT authentication & Vault-backed signing key utilities for App FastAPI gateway."""

import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Any, Dict, Optional

from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from App.vault_client import vault_client

logger = logging.getLogger("App.jinvexa.security")

_EPHEMERAL_FALLBACK_KEY = secrets.token_urlsafe(32)
_bearer = HTTPBearer(auto_error=False)
_LOGIN_WINDOW_SECONDS = 60
_LOGIN_MAX_FAILURES = 15
_login_failures: Dict[str, deque[float]] = defaultdict(deque)
_login_lock = threading.Lock()
_redis_rl_client: Any = None
_redis_rl_init_done = False


def _get_rate_limit_redis():
    global _redis_rl_client, _redis_rl_init_done
    if _redis_rl_init_done:
        return _redis_rl_client
    with _login_lock:
        if _redis_rl_init_done:
            return _redis_rl_client
        _redis_rl_init_done = True
        dsn = os.getenv("REDIS_URL", "").strip()
        if not dsn:
            return None
        try:
            import redis as redis_lib

            client = redis_lib.Redis.from_url(dsn, socket_connect_timeout=1.5, socket_timeout=1.5, decode_responses=True)
            client.ping()
            _redis_rl_client = client
        except Exception as exc:
            logger.warning("Redis rate limiter unavailable, falling back to in-memory limiter: %s", exc)
            _redis_rl_client = None
    return _redis_rl_client


def _is_trusted_proxy(peer_ip: str) -> bool:
    if not peer_ip or peer_ip == "unknown":
        return False
    configured = os.getenv("TRUSTED_PROXY_IPS", "").strip()
    if configured:
        allowed = [item.strip() for item in configured.split(",") if item.strip()]
        try:
            ip = ipaddress.ip_address(peer_ip)
            return any(ip in ipaddress.ip_network(net, strict=False) if "/" in net else peer_ip == net for net in allowed)
        except ValueError:
            return peer_ip in allowed
    try:
        ip = ipaddress.ip_address(peer_ip)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def get_client_ip(request: Request) -> str:
    """Resolve the real client IP while only trusting proxy headers from trusted peers."""
    peer_ip = request.client.host if request.client else "unknown"
    if _is_trusted_proxy(peer_ip):
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            first_hop = forwarded_for.split(",")[0].strip()
            if first_hop:
                return first_hop
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip
    return peer_ip


def _login_rate_key(scope: str, client_ip: str, username: str) -> str:
    return f"jinvexa:rl:login:{scope}:{(client_ip or 'unknown').strip()}:{(username or '').strip().lower()}"


def check_login_rate_limit(scope: str, client_ip: str, username: str) -> None:
    """Reject repeated failed logins with 429 Too Many Requests (Redis-backed when available)."""
    key = _login_rate_key(scope, client_ip, username)
    redis_client = _get_rate_limit_redis()
    if redis_client is not None:
        try:
            count = int(redis_client.get(key) or 0)
            if count >= _LOGIN_MAX_FAILURES:
                ttl = int(redis_client.ttl(key))
                retry_after = max(1, ttl if ttl > 0 else _LOGIN_WINDOW_SECONDS)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many failed login attempts. Please wait before trying again.",
                    headers={"Retry-After": str(retry_after)},
                )
            return
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Redis rate-limit read failed, using in-memory fallback: %s", exc)

    now = time.monotonic()
    with _login_lock:
        attempts = _login_failures.get(key)
        if not attempts:
            return
        while attempts and now - attempts[0] > _LOGIN_WINDOW_SECONDS:
            attempts.popleft()
        if len(attempts) >= _LOGIN_MAX_FAILURES:
            retry_after = max(1, int(_LOGIN_WINDOW_SECONDS - (now - attempts[0])))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please wait before trying again.",
                headers={"Retry-After": str(retry_after)},
            )


def record_login_failure(scope: str, client_ip: str, username: str) -> None:
    key = _login_rate_key(scope, client_ip, username)
    redis_client = _get_rate_limit_redis()
    if redis_client is not None:
        try:
            pipe = redis_client.pipeline()
            pipe.incr(key)
            pipe.expire(key, _LOGIN_WINDOW_SECONDS, nx=True)
            pipe.execute()
            return
        except Exception as exc:
            logger.warning("Redis rate-limit write failed, using in-memory fallback: %s", exc)

    now = time.monotonic()
    with _login_lock:
        attempts = _login_failures[key]
        while attempts and now - attempts[0] > _LOGIN_WINDOW_SECONDS:
            attempts.popleft()
        attempts.append(now)


def clear_login_failures(scope: str, client_ip: str, username: str) -> None:
    key = _login_rate_key(scope, client_ip, username)
    redis_client = _get_rate_limit_redis()
    if redis_client is not None:
        try:
            redis_client.delete(key)
            return
        except Exception as exc:
            logger.warning("Redis rate-limit clear failed, using in-memory fallback: %s", exc)
    with _login_lock:
        _login_failures.pop(key, None)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def get_jwt_secret() -> str:
    services = vault_client.get_secret("jinvexa/services")
    secret = services.get("JWT_SECRET") or os.environ.get("JWT_SECRET") or _EPHEMERAL_FALLBACK_KEY
    return str(secret)


def get_cors_origins() -> list[str]:
    services = vault_client.get_secret("jinvexa/services")
    raw = services.get("CORS_ORIGINS") or "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173"
    return [o.strip() for o in str(raw).split(",") if o.strip()]


def get_platform_admin_credentials() -> tuple[str, str]:
    try:
        admin_cfg = vault_client.get_secret("jinvexa/admin")
    except Exception:
        admin_cfg = {}
    username = str(admin_cfg.get("ADMIN_USERNAME") or os.environ.get("PLATFORM_ADMIN_USER") or "jinvexa-admin")
    password = str(admin_cfg.get("ADMIN_PASSWORD") or os.environ.get("PLATFORM_ADMIN_PASS") or "admin@123")
    return username, password


def verify_platform_admin(username: str, password: str) -> bool:
    expected_user, expected_pass = get_platform_admin_credentials()
    user_ok = hmac.compare_digest((username or "").strip().encode("utf-8"), expected_user.encode("utf-8"))
    pass_ok = hmac.compare_digest((password or "").encode("utf-8"), expected_pass.encode("utf-8"))
    return bool(user_ok and pass_ok)


def create_access_token(
    user_id: int | str,
    username: str,
    expires_hours: int = 24,
    role: str = "learner",
    extra_claims: Optional[Dict[str, Any]] = None,
) -> str:
    now = int(time.time())
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    claims: Dict[str, Any] = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "iat": now,
        "exp": now + expires_hours * 3600,
    }
    if extra_claims:
        for k, v in extra_claims.items():
            if k not in ("sub", "iat", "exp"):
                claims[k] = v
    payload = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(get_jwt_secret().encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> Dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token format")

    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(get_jwt_secret().encode("utf-8"), signing_input, hashlib.sha256).digest()

    try:
        actual_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(actual_sig, expected_sig):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token signature")
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc

    if int(payload.get("exp", 0)) < int(time.time()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")

    if not payload.get("sub"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token missing subject")

    return {
        "user_id": str(payload["sub"]),
        "username": str(payload.get("username", "")),
        "role": str(payload.get("role", "learner")),
        "org_id": payload.get("org_id"),
        "org_name": payload.get("org_name"),
        "org_logo_url": payload.get("org_logo_url"),
        "membership_id": payload.get("membership_id"),
        "category": payload.get("category"),
        "scope_unit_ids": payload.get("scope_unit_ids") or [],
        "scope_group_ids": payload.get("scope_group_ids") or [],
    }


def get_current_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    token: Optional[str] = Query(default=None, description="Optional JWT token for browser media streaming"),
) -> Dict[str, Any]:
    raw_token = creds.credentials if creds and creds.credentials else token
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(raw_token)


def get_admin_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> Dict[str, Any]:
    if not creds or not creds.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Platform admin authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(creds.credentials)
    if payload.get("role") not in ("admin", "platform_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform admin privileges required",
        )
    return payload


def get_any_admin_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> Dict[str, Any]:
    if not creds or not creds.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(creds.credentials)
    if payload.get("role") not in ("admin", "platform_admin", "org_main_admin", "org_sub_admin", "org_viewer"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    return payload
