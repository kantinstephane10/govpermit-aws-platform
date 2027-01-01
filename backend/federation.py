"""Cognito managed login with per-portal public clients, PKCE and one-use state."""

import base64
import hashlib
import os
import re
import secrets
import time
from functools import lru_cache
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse

from .store import database, managed


def portal():
    return os.environ["GOV_PORTAL"] if managed() else "local"


def config():
    keys = (
        "GOV_DSN",
        "GOV_CA",
        "GOV_BUCKET",
        "GOV_KMS_KEY",
        "GOV_QUEUE",
        "GOV_ISSUER",
        "GOV_LOGIN",
        "GOV_URL",
        "GOV_CLIENT",
    )
    if (
        any(not os.getenv(k) for k in keys)
        or portal() not in ("Resident", "Reviewer")
        or os.getenv("GOV_LOCAL") == "1"
    ):
        raise RuntimeError("Invalid managed portal configuration")
    for k in ("GOV_LOGIN", "GOV_URL"):
        if not re.fullmatch(r"https://[A-Za-z0-9.-]+", os.environ[k]):
            raise RuntimeError("HTTPS origin required")
    if not re.fullmatch(
        r"https://cognito-idp\.[a-z0-9-]+\.amazonaws\.com/[\w-]+",
        os.environ["GOV_ISSUER"],
    ):
        raise RuntimeError("Expected Cognito user pool issuer")


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def begin():
    if not managed():
        raise HTTPException(404)
    verifier, state, nonce = [secrets.token_urlsafe(48) for _ in range(3)]
    stamp = int(time.time())
    with database() as db:
        db.execute("DELETE FROM challenges WHERE expires<?", (stamp,))
        db.execute(
            "INSERT INTO challenges VALUES(?,?,?,?,?)",
            (state, verifier, nonce, stamp + 300, portal()),
        )
    params = dict(
        response_type="code",
        client_id=os.environ["GOV_CLIENT"],
        scope="openid email profile",
        redirect_uri=os.environ["GOV_URL"] + "/api/callback",
        state=state,
        nonce=nonce,
        code_challenge_method="S256",
        code_challenge=b64(hashlib.sha256(verifier.encode()).digest()),
    )
    r = RedirectResponse(
        os.environ["GOV_LOGIN"] + "/oauth2/authorize?" + urlencode(params), 303
    )
    r.set_cookie(
        "__Host-oidc", state, secure=True, httponly=True, samesite="lax", max_age=300
    )
    return r


@lru_cache(maxsize=4)
def keys(issuer):
    return jwt.PyJWKClient(issuer + "/.well-known/jwks.json", timeout=5)


def validate(token, nonce):
    issuer = os.environ["GOV_ISSUER"]
    key = keys(issuer).get_signing_key_from_jwt(token).key
    claims = jwt.decode(
        token,
        key,
        algorithms=["RS256"],
        issuer=issuer,
        audience=os.environ["GOV_CLIENT"],
        options={"require": ["exp", "iat", "sub", "nonce", "aud", "iss"]},
    )
    if (
        claims.get("token_use") != "id"
        or claims.get("email_verified") is not True
        or claims["nonce"] != nonce
        or not claims.get("email")
    ):
        raise ValueError("Invalid identity")
    is_staff = "GovPermitReviewers" in claims.get("cognito:groups", [])
    if is_staff != (portal() == "Reviewer"):
        raise ValueError("Portal mismatch")
    return claims


def callback(request: Request, code: str, state: str):
    if not managed() or not secrets.compare_digest(
        state.encode(), request.cookies.get("__Host-oidc", "").encode()
    ):
        raise HTTPException(403, "Sign-in expired.")
    with database() as db:
        saved = db.execute(
            "DELETE FROM challenges WHERE state=? AND portal=? AND expires>? RETURNING verifier,nonce",
            (state, portal(), int(time.time())),
        ).fetchone()
    if not saved:
        raise HTTPException(403, "Sign-in expired.")
    try:
        response = httpx.post(
            os.environ["GOV_LOGIN"] + "/oauth2/token",
            data=dict(
                grant_type="authorization_code",
                client_id=os.environ["GOV_CLIENT"],
                code=code,
                code_verifier=saved["verifier"],
                redirect_uri=os.environ["GOV_URL"] + "/api/callback",
            ),
            timeout=8,
        )
        response.raise_for_status()
        claims = validate(response.json()["id_token"], saved["nonce"])
    except (KeyError, ValueError, jwt.PyJWTError, httpx.HTTPError):
        raise HTTPException(
            403, "Sign-in failed. Return to the portal to try again."
        ) from None
    principal = claims["iss"] + "#" + claims["sub"]
    with database() as db:
        db.execute(
            """INSERT INTO people(email,name,password,role,contact) VALUES(?,?,'!',?,?)
            ON CONFLICT(email) DO UPDATE SET name=excluded.name,contact=excluded.contact,role=excluded.role""",
            (
                principal,
                (claims.get("name") or claims["email"])[:60],
                portal(),
                claims["email"],
            ),
        )
    return principal, min(1800, int(claims["exp"] - time.time()))
