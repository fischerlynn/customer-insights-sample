"""A deliberately small OpenID Connect issuer for local development and tests.

It exists so the sample runs offline with realistic sign-in: authorization code
flow with PKCE (S256 only), RS256 tokens and a published JWKS. It has no
passwords and no sessions: whoever reaches the user picker can be anyone. That
is the point for a demo and the reason it must never be deployed.

The signing key lives only in process memory and is regenerated on every start,
so run a single process (tokens from one process do not verify against another)
and expect existing sign-ins to stop working after a restart.
"""

from __future__ import annotations

import base64
import hashlib
import html
import logging
import re
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.datastructures import FormData

from dev_issuer.config import Settings
from dev_issuer.users import DEMO_USERS, DemoUser

log = logging.getLogger("dev_issuer")

# RFC 7636: a verifier is 43-128 unreserved characters; an S256 challenge is the
# unpadded base64url SHA-256 digest, which is always exactly 43 characters.
_VERIFIER_RE = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")
_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
# state and nonce are opaque to us, but bound them so they cannot be abused to
# make us echo arbitrary amounts of data.
_OPAQUE_RE = re.compile(r"^[\x21-\x7e]{1,512}$")

_MAX_PENDING_CODES = 1000


def _log(event: str, **fields: Any) -> None:
    """Emit a structured event. Callers pass identifiers only, never codes or tokens."""
    log.info(event, extra={"fields": fields})


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


@dataclass(frozen=True)
class AuthRequest:
    client_id: str
    redirect_uri: str
    scope: str
    state: str | None
    nonce: str | None
    code_challenge: str


@dataclass(frozen=True)
class PendingCode:
    request: AuthRequest
    username: str
    expires_at: float


class CodeStore:
    """One-time authorization codes held in memory.

    Redeeming removes the code whatever the outcome, so a code that met a wrong
    verifier cannot be retried and a successful code cannot be replayed.
    """

    def __init__(self, ttl_seconds: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._codes: dict[str, PendingCode] = {}

    def issue(self, request: AuthRequest, username: str) -> str:
        now = self._clock()
        self._codes = {k: v for k, v in self._codes.items() if v.expires_at > now}
        if len(self._codes) >= _MAX_PENDING_CODES:
            # Bounded memory: drop the oldest outstanding code.
            self._codes.pop(next(iter(self._codes)))
        code = secrets.token_urlsafe(32)
        self._codes[code] = PendingCode(request, username, now + self._ttl)
        return code

    def redeem(self, code: str) -> PendingCode | None:
        pending = self._codes.pop(code, None)
        if pending is None or pending.expires_at <= self._clock():
            return None
        return pending


class SigningKey:
    def __init__(self) -> None:
        self._private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = secrets.token_hex(8)
        jwk: dict[str, Any] = jwt.algorithms.RSAAlgorithm.to_jwk(
            self._private.public_key(), as_dict=True
        )
        self.public_jwk = {**jwk, "kid": self.kid, "use": "sig", "alg": "RS256"}

    def sign(self, claims: Mapping[str, Any]) -> str:
        return jwt.encode(dict(claims), self._private, algorithm="RS256", headers={"kid": self.kid})


class OAuthError(Exception):
    """An error in an authorization request.

    ``redirectable`` follows RFC 6749 section 4.1.2.1: once client_id and
    redirect_uri are known to be valid, errors go back to the client; before
    that they are shown here, because redirecting to an unvetted URI is exactly
    what an attacker wants.
    """

    def __init__(self, error: str, description: str, *, redirectable: bool) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.redirectable = redirectable


def _form_str(form: FormData | Mapping[str, Any], key: str) -> str | None:
    value = form.get(key)
    return value if isinstance(value, str) and value != "" else None


# --- HTML ---------------------------------------------------------------------

_STYLE = """
body{font-family:system-ui,sans-serif;margin:0;background:#f5f5f4;color:#1c1917}
.banner{background:#b91c1c;color:#fff;padding:.75rem 1rem;font-weight:600;text-align:center}
main{max-width:32rem;margin:2rem auto;padding:0 1rem}
h1{font-size:1.25rem}
form{display:grid;gap:.5rem}
button{display:flex;justify-content:space-between;padding:.75rem 1rem;border:1px solid #a8a29e;
border-radius:.5rem;background:#fff;font:inherit;cursor:pointer;text-align:left}
button:hover,button:focus-visible{border-color:#1c1917;outline:2px solid #1c1917}
.meta{color:#57534e;font-size:.875rem}
.error{border-left:4px solid #b91c1c;padding:.5rem 1rem;background:#fff}
""".strip()
# Allow exactly this stylesheet and nothing else: no scripts, no external assets.
_STYLE_HASH = base64.b64encode(hashlib.sha256(_STYLE.encode()).digest()).decode()


def _page(title: str, body: str, *, status: int = 200, form_targets: str = "") -> HTMLResponse:
    document = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head><body>"
        '<div class="banner" role="alert" data-testid="dev-issuer-banner">'
        "Development issuer: anyone can sign in as anyone. Do not deploy.</div>"
        f"<main>{body}</main></body></html>"
    )
    # form-action must also cover the redirect that follows the POST, because
    # browsers apply it to the whole redirect chain.
    csp = (
        f"default-src 'none'; style-src 'sha256-{_STYLE_HASH}'; "
        f"form-action 'self' {form_targets}; frame-ancestors 'none'; base-uri 'none'"
    ).replace("  ", " ")
    return HTMLResponse(
        document,
        status_code=status,
        headers={
            "Content-Security-Policy": csp,
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        },
    )


def _picker_body(req: AuthRequest) -> str:
    hidden = {
        "response_type": "code",
        "client_id": req.client_id,
        "redirect_uri": req.redirect_uri,
        "scope": req.scope,
        "state": req.state or "",
        "nonce": req.nonce or "",
        "code_challenge": req.code_challenge,
        "code_challenge_method": "S256",
    }
    inputs = "".join(
        f'<input type="hidden" name="{name}" value="{html.escape(value)}">'
        for name, value in hidden.items()
    )
    buttons = "".join(
        f'<button type="submit" name="username" value="{html.escape(u.username)}" '
        f'data-testid="demo-user-{html.escape(u.username)}">'
        f"<span>{html.escape(u.name)}</span>"
        f'<span class="meta">{html.escape(u.tenant_name)} &middot; '
        f"{html.escape(', '.join(u.roles))}</span></button>"
        for u in DEMO_USERS.values()
    )
    return (
        "<h1>Choose a demo user</h1>"
        f'<form method="post" action="/authorize">{inputs}{buttons}</form>'
    )


def _error_page(title: str, detail: str, status: int) -> HTMLResponse:
    body = f'<h1>{html.escape(title)}</h1><p class="error">{html.escape(detail)}</p>'
    return _page(title, body, status=status)


def _oauth_json_error(error: str, description: str, status: int = 400) -> JSONResponse:
    return JSONResponse(
        {"error": error, "error_description": description},
        status_code=status,
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


# --- application ----------------------------------------------------------------


def create_app(
    settings: Settings | None = None, *, clock: Callable[[], float] = time.monotonic
) -> FastAPI:
    settings = settings or Settings.from_env()
    key = SigningKey()
    codes = CodeStore(settings.code_ttl_seconds, clock=clock)
    origins = frozenset(settings.allowed_origins)
    form_targets = " ".join(settings.allowed_origins)

    app = FastAPI(
        title="Development OIDC issuer (do not deploy)",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    # Browsers fetch discovery, the JWKS and /token cross-origin from the SPA;
    # only the configured web origins may read the responses.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        allow_credentials=False,
        max_age=600,
    )

    @app.middleware("http")
    async def request_log(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Path only: query strings carry state, nonces and id_token_hint.
        started = time.perf_counter()
        response = await call_next(request)
        if request.url.path == "/healthz":  # probed every few seconds; pure noise
            return response
        _log(
            "http.request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        return response

    def mint_access_token(user: DemoUser) -> str:
        now = int(time.time())
        return key.sign(
            {
                "iss": settings.issuer_url,
                "sub": user.username,
                "aud": settings.token_audience,
                "iat": now,
                "exp": now + settings.access_token_ttl_seconds,
                "jti": uuid.uuid4().hex,
                "tenant_id": user.tenant_id,
                "roles": list(user.roles),
                "name": user.name,
                "email": user.email,
            }
        )

    def mint_id_token(user: DemoUser, nonce: str | None) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": settings.issuer_url,
            "sub": user.username,
            "aud": settings.client_id,
            "iat": now,
            "exp": now + settings.access_token_ttl_seconds,
            "auth_time": now,
            "name": user.name,
            "email": user.email,
        }
        if nonce is not None:
            claims["nonce"] = nonce
        return key.sign(claims)

    def parse_auth_request(params: Mapping[str, Any]) -> AuthRequest:
        client_id = _form_str(params, "client_id")
        if client_id != settings.client_id:
            raise OAuthError("unauthorized_client", "Unknown client_id.", redirectable=False)
        redirect_uri = _form_str(params, "redirect_uri")
        if redirect_uri not in settings.redirect_uris:
            raise OAuthError(
                "invalid_request",
                "redirect_uri is not registered for this client.",
                redirectable=False,
            )
        state = _form_str(params, "state")
        nonce = _form_str(params, "nonce")
        for name, value in (("state", state), ("nonce", nonce)):
            if value is not None and not _OPAQUE_RE.match(value):
                # Do not echo a malformed state back; report on our own page.
                raise OAuthError("invalid_request", f"Malformed {name}.", redirectable=False)
        req = AuthRequest(
            client_id=client_id,
            redirect_uri=redirect_uri,
            scope=_form_str(params, "scope") or "",
            state=state,
            nonce=nonce,
            code_challenge=_form_str(params, "code_challenge") or "",
        )
        if _form_str(params, "response_type") != "code":
            raise OAuthError(
                "unsupported_response_type", "Only response_type=code.", redirectable=True
            )
        if "openid" not in req.scope.split():
            raise OAuthError("invalid_scope", "scope must include openid.", redirectable=True)
        if _form_str(params, "code_challenge_method") != "S256" or not _CHALLENGE_RE.match(
            req.code_challenge
        ):
            raise OAuthError("invalid_request", "PKCE with S256 is required.", redirectable=True)
        return req

    def error_redirect(params: Mapping[str, Any], exc: OAuthError) -> Response:
        # Redirect to the registered value, never to the string taken from the
        # request, so this cannot become an open redirect even if a caller
        # reaches it without the check in parse_auth_request.
        requested = _form_str(params, "redirect_uri")
        redirect_uri = next((uri for uri in settings.redirect_uris if uri == requested), None)
        if redirect_uri is None:
            _log("authorize.rejected", error=exc.error, redirected=False)
            return _error_page("Sign-in request rejected", exc.description, 400)
        query = {"error": exc.error, "error_description": exc.description}
        state = _form_str(params, "state")
        if state is not None:
            query["state"] = state
        _log("authorize.rejected", error=exc.error, redirected=True)
        return RedirectResponse(f"{redirect_uri}?{urlencode(query)}", status_code=303)

    def handle_authorize_error(params: Mapping[str, Any], exc: OAuthError) -> Response:
        if exc.redirectable:
            return error_redirect(params, exc)
        _log("authorize.rejected", error=exc.error, redirected=False)
        return _error_page("Sign-in request rejected", exc.description, 400)

    @app.get("/.well-known/openid-configuration")
    async def discovery() -> dict[str, Any]:
        base = settings.issuer_url
        return {
            "issuer": base,
            "authorization_endpoint": f"{base}/authorize",
            "token_endpoint": f"{base}/token",
            "jwks_uri": f"{base}/.well-known/jwks.json",
            "end_session_endpoint": f"{base}/logout",
            "response_types_supported": ["code"],
            "response_modes_supported": ["query"],
            "grant_types_supported": ["authorization_code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "code_challenge_methods_supported": ["S256"],
            "scopes_supported": ["openid", "profile", "email"],
            "claims_supported": [
                "iss",
                "sub",
                "aud",
                "iat",
                "exp",
                "nonce",
                "name",
                "email",
                "tenant_id",
                "roles",
            ],
        }

    @app.get("/.well-known/jwks.json")
    async def jwks() -> dict[str, Any]:
        return {"keys": [key.public_jwk]}

    @app.get("/authorize")
    async def authorize_page(request: Request) -> Response:
        params = request.query_params
        try:
            req = parse_auth_request(params)
        except OAuthError as exc:
            return handle_authorize_error(params, exc)
        if params.get("prompt") == "none":
            # There are no sessions, so a silent sign-in can never succeed.
            return error_redirect(
                params, OAuthError("login_required", "No session.", redirectable=True)
            )
        return _page("Development sign-in", _picker_body(req), form_targets=form_targets)

    @app.post("/authorize")
    async def authorize_submit(request: Request) -> Response:
        form = await request.form()
        try:
            req = parse_auth_request(form)
        except OAuthError as exc:
            return handle_authorize_error(form, exc)
        user = DEMO_USERS.get(_form_str(form, "username") or "")
        if user is None:
            _log("authorize.rejected", error="unknown_user", redirected=False)
            return _error_page("Unknown user", "Pick one of the listed demo users.", 400)
        code = codes.issue(req, user.username)
        query = {"code": code}
        if req.state is not None:
            query["state"] = req.state
        _log(
            "authorize.code_issued",
            client_id=req.client_id,
            sub=user.username,
            redirect_origin=req.redirect_uri.removesuffix("/auth/callback"),
        )
        return RedirectResponse(f"{req.redirect_uri}?{urlencode(query)}", status_code=303)

    @app.post("/token")
    async def token(request: Request) -> Response:
        form = await request.form()
        if _form_str(form, "grant_type") != "authorization_code":
            _log("token.rejected", reason="unsupported_grant_type")
            return _oauth_json_error("unsupported_grant_type", "Only authorization_code.")
        code = _form_str(form, "code")
        verifier = _form_str(form, "code_verifier")
        if code is None or verifier is None:
            _log("token.rejected", reason="missing_parameter")
            return _oauth_json_error("invalid_request", "code and code_verifier are required.")
        pending = codes.redeem(code)
        if pending is None:
            _log("token.rejected", reason="unknown_expired_or_used_code")
            return _oauth_json_error("invalid_grant", "Code is invalid, expired or already used.")
        req = pending.request
        if (
            _form_str(form, "client_id") != req.client_id
            or _form_str(form, "redirect_uri") != req.redirect_uri
        ):
            _log("token.rejected", reason="client_or_redirect_mismatch", sub=pending.username)
            return _oauth_json_error("invalid_grant", "client_id or redirect_uri does not match.")
        if not _VERIFIER_RE.match(verifier) or not secrets.compare_digest(
            pkce_challenge(verifier), req.code_challenge
        ):
            _log("token.rejected", reason="pkce_mismatch", sub=pending.username)
            return _oauth_json_error("invalid_grant", "PKCE verification failed.")

        user = DEMO_USERS[pending.username]
        body = {
            "access_token": mint_access_token(user),
            "id_token": mint_id_token(user, req.nonce),
            "token_type": "Bearer",
            "expires_in": settings.access_token_ttl_seconds,
            "scope": req.scope,
        }
        _log("token.issued", grant="authorization_code", sub=user.username, kid=key.kid)
        return JSONResponse(body, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

    @app.get("/logout")
    async def logout(request: Request) -> Response:
        target = request.query_params.get("post_logout_redirect_uri")
        if not target:
            _log("logout", redirected=False)
            return _page("Signed out", "<h1>Signed out</h1>")
        parts = urlsplit(target)
        origin = f"{parts.scheme}://{parts.netloc}"
        if parts.username is not None or parts.password is not None or origin not in origins:
            _log("logout.rejected", reason="redirect_not_allowed")
            return _error_page("Sign-out rejected", "That return address is not allowed.", 400)
        state = request.query_params.get("state")
        if state and _OPAQUE_RE.match(state):
            separator = "&" if parts.query else "?"
            target = f"{target}{separator}{urlencode({'state': state})}"
        _log("logout", redirected=True, redirect_origin=origin)
        return RedirectResponse(target, status_code=302)

    @app.post("/dev/token")
    async def dev_token(request: Request) -> Response:
        """Mint an access token without a browser, for curl and scripts."""
        try:
            payload = await request.json()
        except ValueError:
            return _oauth_json_error("invalid_request", "Body must be JSON.")
        username = payload.get("username") if isinstance(payload, dict) else None
        user = DEMO_USERS.get(username) if isinstance(username, str) else None
        if user is None:
            _log("token.rejected", reason="unknown_user", grant="dev")
            return _oauth_json_error("invalid_request", "Unknown username.", status=404)
        _log("token.issued", grant="dev", sub=user.username, kid=key.kid)
        return JSONResponse(
            {
                "access_token": mint_access_token(user),
                "token_type": "Bearer",
                "expires_in": settings.access_token_ttl_seconds,
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    _log(
        "issuer.started",
        issuer=settings.issuer_url,
        allowed_origins=list(settings.allowed_origins),
        kid=key.kid,
    )
    return app
