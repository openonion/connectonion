"""One TLS policy for every NAS connection, and why a connection failed.

A connection error used to print one sentence whatever had happened, so a typo in
a host name, a switched-off NAS and a macOS permission all read alike. The reason
is taken from exception types, errno and verify codes; provider and library text
is never repeated to the user.
"""

import errno
import hashlib
import ipaddress
import socket
import ssl
import sys
from urllib.parse import urlsplit

import httpx

# OpenSSL X509_V_ERR_* values, reported as SSLCertVerificationError.verify_code.
NAME_MISMATCH = {62, 64}
EXPIRED = {9, 10}

LOCAL_NETWORK_HELP = (
    'macOS is probably blocking this app from the local network. Open System Settings > Privacy & Security > '
    'Local Network, allow the app that runs co (your terminal, or {binary}), then run the command again.')


def tls_context(ca_cert: str | None, trusted_cert: str | None = None) -> ssl.SSLContext | bool:
    """Trust exactly the certificate the user named, the same way on every Python.

    Python 3.13 turned two verification flags on by default: one accepts a named
    certificate that is not a self-signed root, the other rejects certificates over
    formal details that NAS-generated ones often miss. So one file worked on 3.13
    and not on 3.12, or the reverse. Host name and expiry are checked either way.

    trusted_cert is the one certificate the user accepted by its fingerprint. Only
    that certificate connects, so the name inside it proves nothing more: a NAS
    ships with a certificate that names no address at all.
    """
    if not ca_cert and not trusted_cert:
        return True
    context = ssl.create_default_context(cafile=None if trusted_cert else ca_cert, cadata=trusted_cert)
    context.check_hostname = not trusted_cert
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return context


def fingerprint(certificate: str) -> str:
    """The SHA-256 of a PEM certificate, written the way browsers and openssl show it."""
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(certificate)).digest().hex(':').upper()


def presented_certificate(url: str, timeout: float) -> str:
    """The certificate a server shows, as PEM. Nothing is sent and nothing is trusted yet."""
    parts = urlsplit(url)
    return ssl.get_server_certificate((parts.hostname, parts.port or 443), timeout=timeout)


def endpoint(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or ''
    return f"{f'[{host}]' if ':' in host else host}:{parts.port or 443}"


def _is_local(host: str) -> bool:
    """A LAN address, or a name that resolves to one."""
    if host.endswith('.local'):
        return True
    try:
        found = {host} if _literal(host) else {item[4][0] for item in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    return any(address.is_private and not address.is_loopback
               for address in (ipaddress.ip_address(value.split('%')[0]) for value in found))


def _literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _causes(error: BaseException):
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        yield error
        error = error.__cause__ or error.__context__


def failure(error: httpx.TransportError | OSError, url: str, trusted_cert: str | None = None) -> tuple[str, str, str]:
    """(code, reason, sentence) for a request that got no usable reply from url."""
    where = endpoint(url)
    host = urlsplit(url).hostname or ''
    causes = list(_causes(error))
    certificate = next((item for item in causes if isinstance(item, ssl.SSLCertVerificationError)), None)
    if certificate is not None or 'CERTIFICATE_VERIFY_FAILED' in str(error):
        code = getattr(certificate, 'verify_code', None)
        if code in NAME_MISMATCH:
            return ('tls_error', 'hostname_mismatch',
                    f'The certificate of {where} is for a different host name. Use the name in the certificate '
                    'as the NAS URL, or accept this one certificate with co syno login --trust-cert SHA256.')
        if code in EXPIRED:
            return ('tls_error', 'certificate_expired',
                    f'The certificate of {where} is expired or not valid yet. Renew it in DSM, and check the clock on both sides.')
        if trusted_cert:
            return ('tls_error', 'certificate_changed',
                    f'{where} shows a different certificate from the one accepted at login, so nothing was sent. '
                    'If the certificate was renewed in DSM, run co syno login again.')
        return ('tls_error', 'certificate_untrusted',
                f'The certificate of {where} is not trusted. Pass the CA, or the NAS certificate itself, '
                'with co syno login --ca-cert FILE, or accept this one certificate with --trust-cert SHA256.')
    if any(isinstance(item, ssl.SSLError) for item in causes):
        return 'tls_error', 'tls_failed', f'{where} did not complete a TLS handshake; check that this is the HTTPS port.'
    numbers = {item.errno for item in causes if isinstance(item, OSError)}
    if any(isinstance(item, socket.gaierror) for item in causes):
        # A blocked app cannot ask the local network for a .local name either.
        if sys.platform == 'darwin' and host.endswith('.local'):
            return ('local_network_blocked', 'dns_failed',
                    f'{where} could not be found. ' + LOCAL_NETWORK_HELP.format(binary=sys.executable))
        return 'network_error', 'dns_failed', f'The host name of {where} could not be resolved; check the name and the network.'
    if numbers & {errno.EHOSTUNREACH, errno.ENETUNREACH}:
        if sys.platform == 'darwin' and _is_local(host):
            return ('local_network_blocked', 'no_route',
                    f'No route to {where}. ' + LOCAL_NETWORK_HELP.format(binary=sys.executable))
        return 'network_error', 'no_route', f'No route to {where}; check that this computer is on the NAS network.'
    if errno.ECONNREFUSED in numbers:
        return 'network_error', 'refused', f'{where} refused the connection; check the port and that DSM is running.'
    if isinstance(error, httpx.TimeoutException):
        return 'network_error', 'timeout', f'{where} did not answer in time.'
    if isinstance(error, (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError, httpx.CloseError)):
        return 'network_error', 'reset', f'The connection to {where} was cut off.'
    return 'network_error', 'connection_failed', f'The connection to {where} failed.'
