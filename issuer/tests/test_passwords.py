"""Password hashes, the hashing command line and the DEMO_USER_PASSWORD_HASHES setting."""

from __future__ import annotations

import io
import json
import subprocess
import sys

import pytest

from dev_issuer.config import Settings, parse_password_hashes
from dev_issuer.passwords import (
    DEFAULT_N,
    hash_password,
    main,
    parse_hash,
    verify_password,
)

# Small n keeps the tests fast; the verifier honours whatever the hash says.
FAST = {"n": 16}


def test_hash_round_trip_with_defaults() -> None:
    encoded = hash_password("example-demo-password")
    scheme, n, r, p, _salt, _key = encoded.split(":")
    assert (scheme, int(n), int(r), int(p)) == ("scrypt", DEFAULT_N, 8, 1)
    assert "$" not in encoded and "=" not in encoded
    parsed = parse_hash(encoded)
    assert len(parsed.salt) == 16 and len(parsed.key) == 32
    assert verify_password("example-demo-password", encoded)
    assert not verify_password("example-demo-passwore", encoded)
    assert not verify_password("", encoded)


def test_salt_is_random_and_small_n_is_honoured() -> None:
    first = hash_password("same", **FAST)
    second = hash_password("same", **FAST)
    assert first != second
    assert first.startswith("scrypt:16:8:1:")
    assert verify_password("same", first) and verify_password("same", second)


def test_empty_password_cannot_be_hashed() -> None:
    with pytest.raises(ValueError, match="empty"):
        hash_password("")


@pytest.mark.parametrize(
    "encoded",
    [
        "",
        "not-a-hash",
        "pbkdf2:16:8:1:AAAAAAAAAAAAAAAAAAAAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "scrypt$16$8$1$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "scrypt:16:8:1:AAAAAAAAAAAAAAAAAAAAAA",
        "scrypt:15:8:1:AAAAAAAAAAAAAAAAAAAAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "scrypt:0:8:1:AAAAAAAAAAAAAAAAAAAAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "scrypt:+16:8:1:AAAAAAAAAAAAAAAAAAAAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        # Would need 16 GiB.
        "scrypt:1048576:128:1:AAAAAAAAAAAAAAAAAAAAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "scrypt:65536:32:1:AAAAAAAAAAAAAAAAAAAAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "scrypt:16384:8:999:AAAAAAAAAAAAAAAAAAAAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "scrypt:16:8:1:AAAA+AAAAAAAAAAAAAAAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "scrypt:16:8:1:AAAAAAAAAAAAAAAAAAAAAA==:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "scrypt:16:8:1:AAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "scrypt:16:8:1:AAAAAAAAAAAAAAAAAAAAAA:AAAA",
        "scrypt:16:8:1:AAAAAAAAAAAAAAAAAAAAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA:extra",
    ],
)
def test_malformed_hashes_are_rejected(encoded: str) -> None:
    with pytest.raises(ValueError):
        parse_hash(encoded)
    with pytest.raises(ValueError):
        verify_password("anything", encoded)


# --- command line ---------------------------------------------------------------


def run_cli(stdin: str, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    status = main(list(args), stdin=io.StringIO(stdin), stdout=out, stderr=err)
    return status, out.getvalue(), err.getvalue()


def test_cli_turns_json_into_the_env_format_without_echoing_passwords() -> None:
    passwords = {"orchard-analyst": "first-example-pw", "harbor-admin": "second-example-pw"}
    status, out, err = run_cli(json.dumps(passwords))
    assert status == 0
    assert err == ""
    assert out.endswith("\n") and out.count("\n") == 1
    for password in passwords.values():
        assert password not in out
    parsed = parse_password_hashes(out.strip())
    assert list(parsed) == ["orchard-analyst", "harbor-admin"]
    assert verify_password("first-example-pw", parsed["orchard-analyst"])
    assert verify_password("second-example-pw", parsed["harbor-admin"])
    # And it is exactly what the settings accept.
    assert Settings.from_env({"DEMO_USER_PASSWORD_HASHES": out.strip()}).password_mode


@pytest.mark.parametrize(
    "stdin",
    [
        '{"nobody": "leaky-example-pw"}',
        '{"leaky-example-pw": "orchard-analyst"}',
        '{"orchard-analyst": ""}',
        '{"orchard-analyst": 12345}',
        "{}",
        '["orchard-analyst", "leaky-example-pw"]',
        '{"orchard-analyst": "leaky-example-pw"',
    ],
)
def test_cli_rejects_bad_input_without_echoing_it(stdin: str) -> None:
    status, out, err = run_cli(stdin)
    assert status == 2
    assert out == ""
    assert "error:" in err
    assert "leaky-example-pw" not in err


def test_cli_rejects_arguments() -> None:
    assert run_cli("{}", "--password", "x")[0] == 2
    assert run_cli("", "--help")[0] == 0


def test_cli_runs_as_a_module() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "dev_issuer.passwords"],
        input='{"orchard-admin": "module-example-pw"}',
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("orchard-admin=scrypt:16384:8:1:")
    assert "module-example-pw" not in result.stdout + result.stderr


# --- settings -------------------------------------------------------------------


def test_unset_or_empty_means_open_mode() -> None:
    assert not Settings().password_mode
    assert not Settings.from_env({}).password_mode
    assert not Settings.from_env({"DEMO_USER_PASSWORD_HASHES": "  "}).password_mode


def test_settings_parse_the_hashes() -> None:
    a = hash_password("pw-a", **FAST)
    b = hash_password("pw-b", **FAST)
    settings = Settings.from_env(
        {"DEMO_USER_PASSWORD_HASHES": f" orchard-admin={a} , harbor-analyst={b},"}
    )
    assert settings.password_mode
    assert dict(settings.password_hashes) == {"orchard-admin": a, "harbor-analyst": b}


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("orchard-admin", "username=scrypt"),
        ("=scrypt:16:8:1:x:y", "username=scrypt"),
        ("nobody={good}", "not a demo user"),
        ("orchard-admin=not-a-hash", "malformed"),
        ("orchard-admin=hunter2-example", "malformed"),
        ("orchard-admin={good},orchard-admin={good}", "twice"),
    ],
)
def test_settings_fail_closed_on_bad_values(raw: str, message: str) -> None:
    good = hash_password("pw", **FAST)
    with pytest.raises(ValueError, match=message) as excinfo:
        Settings.from_env({"DEMO_USER_PASSWORD_HASHES": raw.format(good=good)})
    assert "hunter2-example" not in str(excinfo.value)


def test_settings_validate_when_built_directly() -> None:
    with pytest.raises(ValueError, match="not a demo user"):
        Settings(password_hashes={"nobody": hash_password("pw", **FAST)})
    with pytest.raises(ValueError, match="malformed"):
        Settings(password_hashes={"orchard-admin": "scrypt:16:8:1"})
