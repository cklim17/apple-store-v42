import re
from base64 import urlsafe_b64encode
from hashlib import sha256

MAGIC_TTL = 15 * 60
OAUTH_TTL = 10 * 60


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def destination(value: str) -> str:
    if re.fullmatch(r"(catalog|cart|orders|admin|product/[1-9][0-9]{0,18})", value):
        return value
    return "orders"


def email_name(email: str) -> str:
    name = email.split("@", 1)[0].split("+", 1)[0].strip(".")
    return name[:150] or "Покупатель"


def pkce_challenge(verifier: str) -> str:
    return urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
