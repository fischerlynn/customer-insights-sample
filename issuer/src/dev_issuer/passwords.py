"""scrypt password hashes for the demo accounts in password mode.

Encoded form: ``scrypt:<n>:<r>:<p>:<salt>:<hash>``, salt and hash in unpadded
URL-safe base64. The separator is ``:`` because Docker Compose interpolates
``$`` in environment values.

Run ``python -m dev_issuer.passwords`` with a JSON object of
``{"username": "password", ...}`` on stdin to get a ready-made value for
``DEMO_USER_PASSWORD_HASHES`` on stdout. Passwords are never echoed.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import sys
from dataclasses import dataclass
from typing import TextIO

from dev_issuer.users import DEMO_USERS

SCHEME = "scrypt"
DEFAULT_N = 2**14
DEFAULT_R = 8
DEFAULT_P = 1
SALT_BYTES = 16
KEY_BYTES = 32

# Bounds on what a stored hash may demand, so a hostile or mistaken setting
# cannot make every sign-in allocate gigabytes or spin for seconds. OpenSSL
# needs 128 * r * (n + p + 2) bytes; the defaults use about 16 MiB.
_MAX_N = 2**16
_MAX_R = 32
_MAX_P = 16
_MAX_MEMORY = 64 * 1024 * 1024
_MAX_WORK = 2**20  # n * r * p; the defaults are 2**17
_MIN_SALT, _MAX_SALT = 8, 64
_MIN_KEY, _MAX_KEY = 16, 64

_INT_RE = re.compile(r"^[1-9][0-9]{0,6}$")
_B64_RE = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class ScryptHash:
    n: int
    r: int
    p: int
    salt: bytes
    key: bytes


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    if not _B64_RE.match(text) or len(text) % 4 == 1:
        raise ValueError("not unpadded URL-safe base64")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:  # pragma: no cover - regex guards this
        raise ValueError("not unpadded URL-safe base64") from exc


def _memory_needed(n: int, r: int, p: int) -> int:
    return 128 * r * (n + p + 2)


def _check_cost(n: int, r: int, p: int) -> None:
    if n < 2 or n > _MAX_N or n & (n - 1):
        raise ValueError(f"scrypt n must be a power of two between 2 and {_MAX_N}")
    if not 1 <= r <= _MAX_R:
        raise ValueError(f"scrypt r must be between 1 and {_MAX_R}")
    if not 1 <= p <= _MAX_P:
        raise ValueError(f"scrypt p must be between 1 and {_MAX_P}")
    if _memory_needed(n, r, p) > _MAX_MEMORY or n * r * p > _MAX_WORK:
        raise ValueError("scrypt parameters are too expensive")


def parse_hash(encoded: str) -> ScryptHash:
    """Parse and validate an encoded hash; raise ``ValueError`` if it is malformed.

    Messages describe the problem only, never the value, in case someone pasted
    a password where a hash belongs.
    """
    parts = encoded.split(":")
    if len(parts) != 6 or parts[0] != SCHEME:
        raise ValueError("expected scrypt:<n>:<r>:<p>:<salt>:<hash>")
    if not all(_INT_RE.match(part) for part in parts[1:4]):
        raise ValueError("scrypt n, r and p must be positive integers")
    n, r, p = (int(part) for part in parts[1:4])
    _check_cost(n, r, p)
    salt = _b64decode(parts[4])
    key = _b64decode(parts[5])
    if not _MIN_SALT <= len(salt) <= _MAX_SALT:
        raise ValueError(f"salt must be {_MIN_SALT} to {_MAX_SALT} bytes")
    if not _MIN_KEY <= len(key) <= _MAX_KEY:
        raise ValueError(f"hash must be {_MIN_KEY} to {_MAX_KEY} bytes")
    return ScryptHash(n, r, p, salt, key)


def _derive(password: str, n: int, r: int, p: int, salt: bytes, length: int) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        maxmem=_memory_needed(n, r, p) + 1024 * 1024,
        dklen=length,
    )


def hash_password(
    password: str, *, n: int = DEFAULT_N, r: int = DEFAULT_R, p: int = DEFAULT_P
) -> str:
    """Hash ``password`` with a fresh random salt. Tests may pass a smaller ``n``."""
    if not password:
        raise ValueError("password must not be empty")
    _check_cost(n, r, p)
    salt = secrets.token_bytes(SALT_BYTES)
    key = _derive(password, n, r, p, salt, KEY_BYTES)
    return f"{SCHEME}:{n}:{r}:{p}:{_b64encode(salt)}:{_b64encode(key)}"


def verify_password(password: str, encoded: str) -> bool:
    """Return whether ``password`` matches ``encoded``, comparing in constant time.

    A wrong password returns False; a malformed ``encoded`` raises ``ValueError``.
    The cost parameters stored in the hash are honoured. This blocks for as long
    as scrypt takes, so async callers should run it in a worker thread.
    """
    stored = parse_hash(encoded)
    candidate = _derive(password, stored.n, stored.r, stored.p, stored.salt, len(stored.key))
    return hmac.compare_digest(candidate, stored.key)


# --- command line ------------------------------------------------------------

_USAGE = (
    "usage: python -m dev_issuer.passwords < passwords.json\n"
    'Reads {"username": "password", ...} from stdin and prints a value for\n'
    "DEMO_USER_PASSWORD_HASHES. Usernames must be demo users: " + ", ".join(DEMO_USERS) + "\n"
)


def main(
    argv: list[str] | None = None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    args = sys.argv[1:] if argv is None else argv
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    stderr = stderr or sys.stderr
    if args:
        stderr.write(_USAGE)
        return 0 if args in (["-h"], ["--help"]) else 2
    try:
        payload = json.loads(stdin.read())
    except ValueError:
        # The decoder's message is only a position, but say nothing about content.
        stderr.write("error: stdin is not valid JSON\n" + _USAGE)
        return 2
    if not isinstance(payload, dict) or not payload:
        stderr.write("error: expected a non-empty JSON object\n" + _USAGE)
        return 2
    entries: list[str] = []
    for username, password in payload.items():
        if username not in DEMO_USERS:
            # Not echoed: a swapped key and value would put a password here.
            stderr.write("error: unknown username (not a demo user)\n" + _USAGE)
            return 2
        if not isinstance(password, str) or not password:
            stderr.write(f"error: password for {username!r} must be a non-empty string\n")
            return 2
        entries.append(f"{username}={hash_password(password)}")
    stdout.write(",".join(entries) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
