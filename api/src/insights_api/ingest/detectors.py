"""Value and column-name detectors for the privacy gate.

Each detector answers one yes/no question about a single string. They are
deliberately conservative in the direction of rejecting: a false alarm costs
the uploader a re-export, while a miss would store personal data.
"""

from __future__ import annotations

import re

_IDENTIFIER_NAME = re.compile(
    r"(^|_)(e_?mail|mail|phone|mobile|tel|telephone|fax|name|first_?name|last_?name|surname|"
    r"full_?name|address|street|city|postcode|post_?code|zip|zip_?code|ssn|social_security|"
    r"passport|national_?id|tax_?id|dob|birth|birthday|date_of_birth|card|card_?number|pan|"
    r"iban|account|account_?number|sort_?code|ip|ip_?address|device_?id|username|login)($|_)"
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_PHONE_CHARS = re.compile(r"^\+?[\d() .-]+$")
_CARD_CHARS = re.compile(r"^[\d -]+$")
# Two or more capitalised words, optionally hyphenated or with an apostrophe: "Jane Smith".
_PERSON_NAME = re.compile(
    r"^[A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)?(?: [A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)?)+$"
)


def normalise_column(name: str) -> str:
    """Lower-case, trim and collapse separators so ``"E-Mail Address"`` -> ``"e_mail_address"``."""
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def is_identifier_column(name: str) -> bool:
    """True for column names that announce personal data (e-mail, phone, card, ...)."""
    return _IDENTIFIER_NAME.search(normalise_column(name)) is not None


def contains_email(value: str) -> bool:
    return "@" in value and _EMAIL.search(value) is not None


def looks_like_phone(value: str) -> bool:
    """A whole cell made of phone characters with 10-15 digits.

    Requires a leading ``+``, a leading ``0`` or a separator so that plain
    integers (amounts, counters) are not mistaken for phone numbers.
    """
    text = value.strip()
    if not _PHONE_CHARS.match(text):
        return False
    digits = sum(ch.isdigit() for ch in text)
    if not 10 <= digits <= 15:
        return False
    return text.startswith(("+", "0")) or any(sep in text for sep in " .-()")


def luhn_valid(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        digit = int(char)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def looks_like_card_number(value: str) -> bool:
    """13-19 digits (spaces and dashes allowed) that pass the Luhn checksum."""
    text = value.strip()
    if not _CARD_CHARS.match(text):
        return False
    digits = text.replace(" ", "").replace("-", "")
    return 13 <= len(digits) <= 19 and luhn_valid(digits)


def looks_like_person_name(value: str) -> bool:
    return _PERSON_NAME.match(value.strip()) is not None
