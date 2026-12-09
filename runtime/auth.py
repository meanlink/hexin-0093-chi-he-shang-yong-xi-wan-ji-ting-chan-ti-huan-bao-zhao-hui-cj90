"""Local HMAC JWT and the three service roles."""
import base64
import hashlib
import hmac
import json
import os
import time

from runtime.errors import BusinessError

ROLES = ("admin", "operator", "viewer")
HEADER = {"alg": "HS256", "typ": "JWT"}


def encode(value):
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def b64json(obj):
    return encode(json.dumps(obj, separators=(",", ":"), sort_keys=True).encode())


def decode(part):
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def key():
    return os.environ.get("SERVICE_SECRET", "local-example-signing-key").encode()


def signature(message):
    return encode(hmac.new(key(), message.encode("ascii"), hashlib.sha256).digest())


def issue(role):
    if role not in ROLES:
        raise BusinessError("Unknown account", 401)
    first = b64json(HEADER)
    second = b64json({"sub": role, "aud": "local-service", "exp": int(time.time()) + 1800})
    payload = f"{first}.{second}"
    return f"{payload}.{signature(payload)}"


def identify(value):
    if not value or not value.startswith("Bearer ") or len(value) > 1200:
        raise BusinessError("A bearer session is required", 401, code="authentication")
    try:
        first, second, actual = value[7:].split(".")
        if not hmac.compare_digest(actual, signature(f"{first}.{second}")) or decode(first) != HEADER:
            raise ValueError("Untrusted session")
        claims = decode(second)
        if claims["sub"] not in ROLES or claims["aud"] != "local-service" or claims["exp"] <= time.time():
            raise ValueError("Session expired")
        return claims["sub"]
    except (ValueError, KeyError, TypeError, UnicodeError, AttributeError):
        raise BusinessError("Invalid or expired bearer session", 401, code="authentication") from None


def sign_in(body):
    role = body.get("role")
    supplied = body.get("password")
    if role not in ROLES or not isinstance(supplied, str):
        raise BusinessError("Invalid credentials", 401, code="authentication")
    expected = os.environ.get(f"SERVICE_PASSWORD_{role.upper()}", f"{role}-demo")
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise BusinessError("Invalid credentials", 401, code="authentication")
    return {"token": issue(role), "role": role, "valid_seconds": 1800}
