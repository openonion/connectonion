"""Did Amazon or Baidu sign this request? The checks that both publish for a skill on your own server (#4390)."""

import base64
import posixpath
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse


class Refused(ValueError):
    """A request that did not come from the maker, or not for this skill."""


_known = {}  # address -> its certificates; the makers use one address for months


def certificates(address: Optional[str], host: str, folder: str) -> list:
    """The certificates that signed a request, only from the one place where the maker keeps them."""
    import httpx
    from cryptography.x509 import load_pem_x509_certificates

    try:
        parsed = urlparse(address or "")
        fits = (parsed.scheme.lower(), parsed.hostname, parsed.port or 443, parsed.username) == ("https", host, 443, None)
    except ValueError:
        fits = False
    if not fits or not posixpath.normpath(parsed.path).startswith(folder):
        raise Refused(f"its certificate is not from https://{host}{folder}")
    url = f"https://{host}{posixpath.normpath(parsed.path)}"
    if url not in _known:
        try:
            answer = httpx.get(url, timeout=3)
            answer.raise_for_status()
            if len(_known) > 8:
                _known.clear()
            _known[url] = load_pem_x509_certificates(answer.content)
        except (httpx.HTTPError, ValueError) as error:
            raise Refused(f"its certificate could not be read ({type(error).__name__})") from None
    return _known[url]


def check_name(signer, name: str) -> None:
    from cryptography import x509

    now = datetime.now(timezone.utc)
    try:
        names = signer.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        names = []
    if name not in names or not signer.not_valid_before_utc <= now <= signer.not_valid_after_utc:
        raise Refused(f"its certificate is not a current one of {name}")


def check_chain(chain: list, name: str) -> None:
    import httpx
    from cryptography import x509
    from cryptography.x509 import verification

    roots = [x509.load_der_x509_certificate(one) for one in httpx.create_ssl_context().get_ca_certs(binary_form=True)]
    try:
        verification.PolicyBuilder().store(verification.Store(roots)).build_server_verifier(x509.DNSName(name)).verify(chain[0], chain[1:])
    except verification.VerificationError as error:
        raise Refused(f"its certificate is not one of {name} ({error})") from None


def check_signature(signer, signature: Optional[str], body: bytes, digest) -> None:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15

    try:
        signer.public_key().verify(base64.b64decode(signature or "", validate=True), body, PKCS1v15(), digest)
    except (InvalidSignature, ValueError):
        raise Refused("its signature does not match") from None

