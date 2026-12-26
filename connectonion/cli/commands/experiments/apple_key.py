"""Short-lived tokens from a private key that Apple gives once as a .p8 file: App Store Connect and Apple Maps."""

import base64
import binascii
import json
import re
import time

from .api import ExperimentError, key


def _part(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _private_key(name: str):
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import load_der_private_key

    from ....environment import load_environment, setting

    load_environment()
    # The BEGIN line starts with a dash, which co env set takes for an option, and then prints the key in its error
    save = f"co env set {name} \"$(grep -v -e ----- AuthKey_XXXX.p8 | tr -d '\\n')\" --secret"
    text = setting(name)
    if not text:
        raise ExperimentError(f"{name} is missing: the key from Apple's .p8 file, without its first and last line. Next: {save}")
    body = re.sub(r"-----[^-]+-----|\\n|\s", "", text)
    try:
        private = load_der_private_key(base64.b64decode(body, validate=True), None)
    except (binascii.Error, ValueError, TypeError):
        private = None
    if not isinstance(private, ec.EllipticCurvePrivateKey) or private.key_size != 256:
        raise ExperimentError(f"{name} is not the key from one of Apple's .p8 files. Next: {save}")
    return private


def apple_token(settings: str, claims: dict, seconds: int = 600) -> str:
    """A token signed with ES256. settings is the first word of its two settings, as in APPSTORE_KEY_ID."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    from cryptography.hazmat.primitives.hashes import SHA256

    header = {"alg": "ES256", "kid": key(f"{settings}_KEY_ID"), "typ": "JWT"}
    now = int(time.time())
    parts = [header, {**claims, "iat": now, "exp": now + seconds}]
    signed = ".".join(_part(json.dumps(part).encode()) for part in parts)
    signature = _private_key(f"{settings}_PRIVATE_KEY").sign(signed.encode(), ec.ECDSA(SHA256()))
    return f"{signed}.{_part(b''.join(number.to_bytes(32, 'big') for number in decode_dss_signature(signature)))}"
