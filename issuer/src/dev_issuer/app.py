"""A deliberately small OpenID Connect issuer for local development and demos.

It exists so the sample runs with realistic sign-in: authorization code flow
with PKCE (S256 only), RS256 tokens and a published JWKS. It has two modes.

Open mode (the default, ``DEMO_USER_PASSWORD_HASHES`` unset): no passwords and
no sessions; whoever reaches the user picker can be anyone. That is the point
for local development and tests, and the reason open mode must never be
reachable from a network you do not control.

Password mode (``DEMO_USER_PASSWORD_HASHES`` set): each listed demo account
needs its password (scrypt hashes, see passwords.py), failures are throttled,
and the password-less ``/dev/token`` shortcut is switched off. It exists so a
hosted demonstration with synthetic data can sit behind per-account passwords.

Neither mode is a production identity provider: the signing key and the
authorization codes live only in process memory, the users are fixed, and there
is no MFA, account recovery or session management. The key is regenerated on
every start, so run a single process (tokens from one process do not verify
against another) and expect existing sign-ins to stop working after a restart.
"""

from __future__ import annotations

import base64
import hashlib
import html
import logging
import math
import re
import secrets
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

import anyio
import anyio.to_thread
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.datastructures import FormData

from dev_issuer.config import Settings
from dev_issuer.passwords import hash_password, parse_hash, verify_password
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

# Password mode. Anything longer is refused (after the same dummy work).
_MAX_PASSWORD_CHARS = 1024
# scrypt allocates ~16 MiB per call; cap how many run at once.
_MAX_CONCURRENT_VERIFICATIONS = 4
_WRONG_PASSWORD = "Wrong user or password."  # noqa: S105 - a message, not a password
_TOO_MANY_ATTEMPTS = "Too many attempts. Try again later."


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


@dataclass
class _LockState:
    failures: int = 0  # consecutive, since the last lockout or success
    lockouts: int = 0  # since the last success
    locked_until: float = 0.0
    in_flight: int = 0


class LoginThrottle:
    """In-memory brute-force limits for password sign-in.

    Per username: after ``max_failures`` consecutive failures the name is
    locked for ``base_lock`` seconds, doubling on each further lockout up to
    ``max_lock``; a success resets it. Globally: at most ``global_max``
    failures per rolling ``global_window`` seconds across all names.

    Memory is bounded: only the known usernames get their own state, every
    other name shares one bucket, and the global window keeps at most
    ``global_max`` timestamps. Attempts still being verified count as pending
    failures, so a burst of concurrent requests cannot slip past the limits
    while scrypt runs.
    """

    _OTHER = "\x00other"  # cannot collide with a real username

    def __init__(
        self,
        known_usernames: Iterable[str],
        clock: Callable[[], float],
        *,
        max_failures: int = 5,
        base_lock: float = 60.0,
        max_lock: float = 15 * 60.0,
        global_max: int = 30,
        global_window: float = 60.0,
    ) -> None:
        self._clock = clock
        self._max_failures = max_failures
        self._base_lock = base_lock
        self._max_lock = max_lock
        self._global_max = global_max
        self._global_window = global_window
        self._states = {name: _LockState() for name in (*known_usernames, self._OTHER)}
        self._recent: deque[float] = deque(maxlen=global_max)
        self._in_flight = 0

    def _state(self, username: str) -> _LockState:
        return self._states.get(username) or self._states[self._OTHER]

    def _prune(self, now: float) -> None:
        while self._recent and self._recent[0] <= now - self._global_window:
            self._recent.popleft()

    def begin(self, username: str) -> float | None:
        """Reserve an attempt, or return seconds to wait if it must not be made."""
        now = self._clock()
        self._prune(now)
        state = self._state(username)
        if state.locked_until > now:
            return state.locked_until - now
        if len(self._recent) + self._in_flight >= self._global_max:
            if len(self._recent) >= self._global_max:
                return self._recent[0] + self._global_window - now
            return 1.0  # full of attempts still being checked
        if state.failures + state.in_flight >= self._max_failures:
            return 1.0
        state.in_flight += 1
        self._in_flight += 1
        return None

    def finish(self, username: str, *, success: bool) -> float | None:
        """Record the outcome of a reserved attempt; return the lock length if it locked."""
        now = self._clock()
        state = self._state(username)
        state.in_flight -= 1
        self._in_flight -= 1
        if success:
            state.failures = state.lockouts = 0
            state.locked_until = 0.0
            return None
        self._prune(now)
        self._recent.append(now)
        state.failures += 1
        if state.failures < self._max_failures:
            return None
        duration = min(self._base_lock * (1 << state.lockouts), self._max_lock)
        state.failures = 0
        state.lockouts = min(state.lockouts + 1, 32)  # past the cap anyway; no overflow
        state.locked_until = now + duration
        return duration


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
.banner.demo{background:#1e3a8a}
fieldset{border:1px solid #a8a29e;border-radius:.5rem;padding:.5rem 1rem;margin:0;background:#fff}
legend{font-weight:600;padding:0 .25rem}
.account{display:flex;gap:.75rem;align-items:baseline;padding:.5rem 0;cursor:pointer}
.account input{margin:0}
.account .meta{margin-left:auto}
.field{display:grid;gap:.25rem;margin-top:.5rem}
label{font-weight:600}
.account,.account span{font-weight:400}
input[type=password]{padding:.6rem .75rem;border:1px solid #a8a29e;border-radius:.5rem;font:inherit}
input:focus-visible{outline:2px solid #1c1917;outline-offset:1px}
button.primary{justify-content:center;background:#1c1917;color:#fff;margin-top:.5rem}
""".strip()
# Allow exactly this stylesheet and nothing else: no scripts, no external assets.
# One stylesheet serves both modes, so there is still a single hash.
_STYLE_HASH = base64.b64encode(hashlib.sha256(_STYLE.encode()).digest()).decode()

# The pages' icon, served by the issuer itself so the policy only needs img-src 'self'.
_FAVICON_PATH = "/favicon.svg"
_FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    '<rect width="16" height="16" rx="3" fill="#1f4e79"/>'
    '<circle cx="8" cy="6" r="2.5" fill="#fff"/>'
    '<path d="M3.5 13.5a4.5 4.5 0 0 1 9 0z" fill="#fff"/></svg>'
)

_OPEN_BANNER = (
    '<div class="banner" role="alert" data-testid="dev-issuer-banner">'
    "Development issuer: anyone can sign in as anyone. Do not deploy.</div>"
)
_DEMO_BANNER = (
    '<div class="banner demo" role="note" data-testid="dev-issuer-banner">'
    "Demonstration sign-in: fixed demo accounts and synthetic data. "
    "Not a production identity provider.</div>"
)


def _page(
    title: str,
    body: str,
    *,
    password_mode: bool = False,
    status: int = 200,
    form_targets: str = "",
    headers: Mapping[str, str] | None = None,
) -> HTMLResponse:
    banner = _DEMO_BANNER if password_mode else _OPEN_BANNER
    document = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<link rel="icon" type="image/svg+xml" href="{_FAVICON_PATH}">'
        f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head><body>"
        f"{banner}<main>{body}</main></body></html>"
    )
    # form-action must also cover the redirect that follows the POST, because
    # browsers apply it to the whole redirect chain.
    csp = (
        f"default-src 'none'; img-src 'self'; style-src 'sha256-{_STYLE_HASH}'; "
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
            **(headers or {}),
        },
    )


def _hidden_inputs(req: AuthRequest) -> str:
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
    return "".join(
        f'<input type="hidden" name="{name}" value="{html.escape(value)}">'
        for name, value in hidden.items()
    )


def _picker_body(req: AuthRequest) -> str:
    inputs = _hidden_inputs(req)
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


def _signin_body(
    req: AuthRequest,
    usernames: Iterable[str],
    *,
    error: str | None = None,
    selected: str | None = None,
) -> str:
    """Password mode: choose an account, type its password. No scripts needed."""
    accounts = []
    for username in usernames:
        u = DEMO_USERS[username]
        name = html.escape(u.username)
        checked = " checked" if username == selected else ""
        accounts.append(
            f'<label class="account"><input type="radio" name="username" value="{name}" '
            f'data-testid="demo-user-{name}" required{checked}>'
            f"<span>{html.escape(u.name)}</span>"
            f'<span class="meta">{html.escape(u.tenant_name)} &middot; '
            f"{html.escape(', '.join(u.roles))}</span></label>"
        )
    message = (
        f'<p class="error" role="alert" data-testid="sign-in-error">{html.escape(error)}</p>'
        if error
        else ""
    )
    return (
        f"<h1>Sign in to the demonstration</h1>{message}"
        f'<form method="post" action="/authorize">{_hidden_inputs(req)}'
        f"<fieldset><legend>Demo account</legend>{''.join(accounts)}</fieldset>"
        '<div class="field"><label for="password">Password</label>'
        '<input id="password" type="password" name="password" '
        'autocomplete="current-password" required data-testid="demo-password"></div>'
        '<button type="submit" class="primary" data-testid="demo-sign-in">Sign in</button>'
        "</form>"
    )


def _error_page(
    title: str, detail: str, status: int, *, password_mode: bool = False
) -> HTMLResponse:
    body = f'<h1>{html.escape(title)}</h1><p class="error">{html.escape(detail)}</p>'
    return _page(title, body, status=status, password_mode=password_mode)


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
    password_mode = settings.password_mode
    hashes = settings.password_hashes
    signin_users = [name for name in DEMO_USERS if name in hashes]
    throttle = LoginThrottle(DEMO_USERS, clock)
    # Verified against when the user is unknown or has no hash, so every
    # attempt costs one scrypt run and timing does not reveal who exists. Its
    # cost parameters match the most expensive configured hash.
    dummy_hash = ""
    if password_mode:
        costs = max(map(parse_hash, hashes.values()), key=lambda h: h.n * h.r * h.p)
        dummy_hash = hash_password(secrets.token_urlsafe(16), n=costs.n, r=costs.r, p=costs.p)
    limiter: anyio.CapacityLimiter | None = None

    def page(
        title: str,
        body: str,
        *,
        status: int = 200,
        with_form: bool = False,
        headers: Mapping[str, str] | None = None,
    ) -> HTMLResponse:
        return _page(
            title,
            body,
            password_mode=password_mode,
            status=status,
            form_targets=form_targets if with_form else "",
            headers=headers,
        )

    def error_page(title: str, detail: str, status: int) -> HTMLResponse:
        return _error_page(title, detail, status, password_mode=password_mode)

    app = FastAPI(
        title="Demonstration OIDC issuer (not a production identity provider)",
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
            return error_page("Sign-in request rejected", exc.description, 400)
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
        return error_page("Sign-in request rejected", exc.description, 400)

    def issue_code(req: AuthRequest, user: DemoUser) -> Response:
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

    def signin_page(
        req: AuthRequest,
        *,
        status: int = 200,
        error: str | None = None,
        selected: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> HTMLResponse:
        body = _signin_body(req, signin_users, error=error, selected=selected)
        return page("Demo sign-in", body, status=status, with_form=True, headers=headers)

    async def check_password(password: str, encoded: str) -> bool:
        nonlocal limiter
        if limiter is None:  # created lazily: it belongs to the running event loop
            limiter = anyio.CapacityLimiter(_MAX_CONCURRENT_VERIFICATIONS)
        return await anyio.to_thread.run_sync(verify_password, password, encoded, limiter=limiter)

    async def password_submit(req: AuthRequest, form: FormData) -> Response:
        username = _form_str(form, "username") or ""
        # Log the name only if it is a real demo user, never arbitrary input.
        known = username if username in DEMO_USERS else None
        selected = username if username in hashes else None
        wait = throttle.begin(username)
        if wait is not None:
            retry_after = max(1, math.ceil(wait))
            _log("authorize.throttled", sub=known, retry_after=retry_after)
            return signin_page(
                req,
                status=429,
                error=_TOO_MANY_ATTEMPTS,
                selected=selected,
                headers={"Retry-After": str(retry_after)},
            )
        success = False
        try:
            raw = form.get("password")
            password = raw if isinstance(raw, str) and len(raw) <= _MAX_PASSWORD_CHARS else ""
            encoded = hashes.get(username)
            # Exactly one scrypt run per attempt, whoever it names.
            matched = await check_password(password, encoded or dummy_hash)
            success = matched and encoded is not None and password != ""
        finally:
            locked_for = throttle.finish(username, success=success)
        if success:
            return issue_code(req, DEMO_USERS[username])
        _log("authorize.password_rejected", sub=known, known_user=known is not None)
        if locked_for is not None:
            _log("authorize.locked", sub=known, seconds=int(locked_for))
        return signin_page(req, status=401, error=_WRONG_PASSWORD, selected=selected)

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

    @app.get(_FAVICON_PATH, include_in_schema=False)
    async def favicon() -> Response:
        return Response(
            _FAVICON_SVG,
            media_type="image/svg+xml",
            headers={
                "Cache-Control": "public, max-age=86400",
                "X-Content-Type-Options": "nosniff",
            },
        )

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
        if password_mode:
            return signin_page(req)
        return page("Development sign-in", _picker_body(req), with_form=True)

    @app.post("/authorize")
    async def authorize_submit(request: Request) -> Response:
        form = await request.form()
        try:
            req = parse_auth_request(form)
        except OAuthError as exc:
            return handle_authorize_error(form, exc)
        if password_mode:
            return await password_submit(req, form)
        user = DEMO_USERS.get(_form_str(form, "username") or "")
        if user is None:
            _log("authorize.rejected", error="unknown_user", redirected=False)
            return error_page("Unknown user", "Pick one of the listed demo users.", 400)
        return issue_code(req, user)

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
            return page("Signed out", "<h1>Signed out</h1>")
        parts = urlsplit(target)
        origin = f"{parts.scheme}://{parts.netloc}"
        if parts.username is not None or parts.password is not None or origin not in origins:
            _log("logout.rejected", reason="redirect_not_allowed")
            return error_page("Sign-out rejected", "That return address is not allowed.", 400)
        state = request.query_params.get("state")
        if state and _OPAQUE_RE.match(state):
            separator = "&" if parts.query else "?"
            target = f"{target}{separator}{urlencode({'state': state})}"
        _log("logout", redirected=True, redirect_origin=origin)
        return RedirectResponse(target, status_code=302)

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

    # A password-less token shortcut would bypass password mode entirely, so it
    # exists only in open mode.
    if not password_mode:
        app.add_api_route("/dev/token", dev_token, methods=["POST"])

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    _log(
        "issuer.started",
        issuer=settings.issuer_url,
        allowed_origins=list(settings.allowed_origins),
        kid=key.kid,
        password_mode=password_mode,
        password_users=signin_users,
    )
    return app
