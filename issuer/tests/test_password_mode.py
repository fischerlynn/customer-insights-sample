"""Password mode: per-account passwords, a generic failure message and throttling."""

from __future__ import annotations

import logging
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from dev_issuer import passwords
from dev_issuer.app import LoginThrottle
from dev_issuer.config import Settings
from dev_issuer.passwords import hash_password

from .conftest import REDIRECT_URI, WEB_ORIGIN, FakeClock, Pkce
from .test_flow import authorize_params, exchange, verify

# Throwaway test values. Small n keeps each verification well under a millisecond.
PASSWORDS = {"orchard-analyst": "orchard-test-pw", "harbor-admin": "harbor-test-pw"}
HASHES = {user: hash_password(pw, n=16) for user, pw in PASSWORDS.items()}
WRONG = "Wrong user or password."
TOO_MANY = "Too many attempts. Try again later."


@pytest.fixture
def settings() -> Settings:
    return Settings(
        issuer_url="http://localhost:9000",
        allowed_origins=(WEB_ORIGIN, "http://localhost:5173"),
        password_hashes=HASHES,
    )


async def sign_in(
    client: httpx.AsyncClient, pkce: Pkce, username: str, password: str | None
) -> httpx.Response:
    data = {**authorize_params(pkce), "username": username}
    if password is not None:
        data["password"] = password
    return await client.post("/authorize", data=data)


def assert_rejected(response: httpx.Response) -> None:
    assert response.status_code == 401
    assert "location" not in response.headers
    assert WRONG in response.text
    # The form is shown again with the authorization request intact.
    assert 'name="code_challenge"' in response.text
    assert 'value="state-123"' in response.text


async def test_page_lists_only_users_with_hashes_and_has_the_demo_banner(
    client: httpx.AsyncClient, pkce: Pkce
) -> None:
    page = await client.get("/authorize", params=authorize_params(pkce))
    assert page.status_code == 200
    text = page.text
    assert 'type="radio" name="username" value="orchard-analyst"' in text
    assert 'data-testid="demo-user-orchard-analyst"' in text
    assert 'data-testid="demo-user-harbor-admin"' in text
    assert 'data-testid="demo-user-orchard-admin"' not in text
    assert 'data-testid="demo-user-harbor-analyst"' not in text
    assert (
        'type="password" name="password" autocomplete="current-password" required '
        'data-testid="demo-password"'
    ) in text
    assert '<label for="password">' in text and 'id="password"' in text
    assert "<fieldset><legend>" in text
    assert 'data-testid="demo-sign-in"' in text
    assert 'data-testid="dev-issuer-banner"' in text
    assert "Demonstration sign-in: fixed demo accounts and synthetic data." in text
    assert "anyone can sign in as anyone" not in text
    assert "<script" not in text
    csp = page.headers["content-security-policy"]
    assert "default-src 'none'" in csp
    assert "style-src 'sha256-" in csp
    assert f"form-action 'self' {WEB_ORIGIN}" in csp


async def test_correct_password_completes_the_code_flow(
    client: httpx.AsyncClient, pkce: Pkce
) -> None:
    response = await sign_in(client, pkce, "harbor-admin", PASSWORDS["harbor-admin"])
    assert response.status_code == 303
    location = urlsplit(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == REDIRECT_URI
    query = parse_qs(location.query)
    assert query["state"] == ["state-123"]

    tokens = await exchange(client, query["code"][0], pkce.verifier)
    assert tokens.status_code == 200
    access = await verify(client, tokens.json()["access_token"], "insights-api")
    assert access["sub"] == "harbor-admin"


@pytest.mark.parametrize(
    ("username", "password"),
    [
        ("orchard-analyst", "wrong-test-pw"),  # wrong password
        ("orchard-analyst", PASSWORDS["harbor-admin"]),  # another user's password
        ("orchard-analyst", ""),  # empty
        ("orchard-analyst", None),  # missing
        ("orchard-analyst", "x" * 5000),  # absurdly long
        ("orchard-admin", "anything"),  # demo user without a hash
        ("nobody", "anything"),  # unknown user
        ("", "anything"),  # no user chosen
    ],
)
async def test_failures_all_look_the_same(
    client: httpx.AsyncClient, pkce: Pkce, username: str, password: str | None
) -> None:
    assert_rejected(await sign_in(client, pkce, username, password))


async def test_every_attempt_costs_exactly_one_verification(
    client: httpx.AsyncClient, pkce: Pkce, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    real = passwords.verify_password

    def counting(password: str, encoded: str) -> bool:
        calls.append(encoded)
        return real(password, encoded)

    monkeypatch.setattr("dev_issuer.app.verify_password", counting)
    for username in ("nobody", "orchard-admin", "orchard-analyst"):
        assert_rejected(await sign_in(client, pkce, username, "wrong-test-pw"))
    assert len(calls) == 3
    # Unknown and hashless users are checked against a dummy with the same cost.
    assert calls[0] == calls[1] != calls[2]
    assert calls[0].split(":")[1:4] == calls[2].split(":")[1:4]


async def test_lockout_after_five_failures_then_unlock(
    client: httpx.AsyncClient, pkce: Pkce, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = PASSWORDS["orchard-analyst"]
    for _ in range(5):
        assert_rejected(await sign_in(client, pkce, "orchard-analyst", "wrong-test-pw"))

    calls: list[str] = []
    real = passwords.verify_password

    def counting(password: str, encoded: str) -> bool:
        calls.append(encoded)
        return real(password, encoded)

    monkeypatch.setattr("dev_issuer.app.verify_password", counting)
    locked = await sign_in(client, pkce, "orchard-analyst", good)
    assert locked.status_code == 429
    assert locked.headers["retry-after"] == "60"
    assert TOO_MANY in locked.text
    assert "location" not in locked.headers
    assert calls == []  # no verification while locked

    # Other users are unaffected.
    other = await sign_in(client, pkce, "harbor-admin", PASSWORDS["harbor-admin"])
    assert other.status_code == 303

    clock.now += 30
    assert (await sign_in(client, pkce, "orchard-analyst", good)).headers["retry-after"] == "30"
    clock.now += 31
    assert (await sign_in(client, pkce, "orchard-analyst", good)).status_code == 303


async def test_lockouts_double(client: httpx.AsyncClient, pkce: Pkce, clock: FakeClock) -> None:
    for expected in ("60", "120", "240"):
        for _ in range(5):
            assert_rejected(await sign_in(client, pkce, "orchard-analyst", "wrong-test-pw"))
        locked = await sign_in(client, pkce, "orchard-analyst", "wrong-test-pw")
        assert locked.status_code == 429
        assert locked.headers["retry-after"] == expected
        clock.now += int(expected)


async def test_success_resets_the_counter(client: httpx.AsyncClient, pkce: Pkce) -> None:
    good = PASSWORDS["orchard-analyst"]
    for _ in range(4):
        assert_rejected(await sign_in(client, pkce, "orchard-analyst", "wrong-test-pw"))
    assert (await sign_in(client, pkce, "orchard-analyst", good)).status_code == 303
    for _ in range(4):
        assert_rejected(await sign_in(client, pkce, "orchard-analyst", "wrong-test-pw"))
    assert (await sign_in(client, pkce, "orchard-analyst", good)).status_code == 303


async def test_global_cap_across_users(
    client: httpx.AsyncClient, pkce: Pkce, clock: FakeClock
) -> None:
    # Stay under every per-user limit (a success resets it) but reach 30
    # failures within the minute.
    good = PASSWORDS["orchard-analyst"]
    failures = 0
    while failures < 30:
        for _ in range(min(4, 30 - failures)):
            assert_rejected(await sign_in(client, pkce, "orchard-analyst", "wrong-test-pw"))
            failures += 1
        if failures < 30:
            assert (await sign_in(client, pkce, "orchard-analyst", good)).status_code == 303
        clock.now += 1

    capped = await sign_in(client, pkce, "harbor-admin", PASSWORDS["harbor-admin"])
    assert capped.status_code == 429
    assert TOO_MANY in capped.text
    assert 1 <= int(capped.headers["retry-after"]) <= 60

    clock.now += 60
    ok = await sign_in(client, pkce, "harbor-admin", PASSWORDS["harbor-admin"])
    assert ok.status_code == 303


async def test_unknown_names_share_one_bucket(client: httpx.AsyncClient, pkce: Pkce) -> None:
    for i in range(5):
        assert_rejected(await sign_in(client, pkce, f"stranger-{i}", "wrong-test-pw"))
    assert (await sign_in(client, pkce, "stranger-99", "x")).status_code == 429
    # Real users keep working.
    good = await sign_in(client, pkce, "orchard-analyst", PASSWORDS["orchard-analyst"])
    assert good.status_code == 303


async def test_dev_token_is_disabled(client: httpx.AsyncClient) -> None:
    response = await client.post("/dev/token", json={"username": "orchard-admin"})
    assert response.status_code == 404


async def test_logs_hold_no_passwords_hashes_or_unknown_names(
    client: httpx.AsyncClient, pkce: Pkce, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="dev_issuer")
    for _ in range(5):
        await sign_in(client, pkce, "orchard-analyst", "wrong-test-pw")
    await sign_in(client, pkce, "orchard-analyst", "wrong-test-pw")
    await sign_in(client, pkce, "made-up-name", "wrong-test-pw")
    await sign_in(client, pkce, "harbor-admin", PASSWORDS["harbor-admin"])

    events = [r.getMessage() for r in caplog.records]
    for event in ("authorize.password_rejected", "authorize.locked", "authorize.throttled"):
        assert event in events
    logged = " ".join(f"{r.getMessage()} {getattr(r, 'fields', {})}" for r in caplog.records)
    assert "orchard-analyst" in logged
    for secret in ("wrong-test-pw", "made-up-name", *PASSWORDS.values(), *HASHES.values()):
        assert secret not in logged
    for encoded in HASHES.values():
        assert encoded.split(":")[-1] not in logged


def test_throttle_counts_attempts_in_flight() -> None:
    clock = FakeClock()
    throttle = LoginThrottle(["alice"], clock)
    for _ in range(5):
        assert throttle.begin("alice") is None
    assert throttle.begin("alice") == 1.0  # five still being verified
    for _ in range(4):
        assert throttle.finish("alice", success=False) is None
    assert throttle.finish("alice", success=False) == 60.0
    assert throttle.begin("alice") == 60.0


def test_throttle_lock_is_capped_at_fifteen_minutes() -> None:
    clock = FakeClock()
    throttle = LoginThrottle(["alice"], clock, global_max=10_000)
    durations = []
    for _ in range(8):
        for _ in range(5):
            assert throttle.begin("alice") is None
            locked = throttle.finish("alice", success=False)
        assert locked is not None
        durations.append(locked)
        clock.now += locked
    assert durations == [60, 120, 240, 480, 900, 900, 900, 900]
