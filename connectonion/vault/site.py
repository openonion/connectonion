"""
Purpose: Is this page the site an entry was saved for? Decided by code, from addresses alone
LLM-Note:
  Dependencies: imports from [urllib.parse] | imported by [cli/browser_agent/vault_fill.py] | tested by [tests/unit/test_vault_entries_and_sites.py]
  Data flow: site(url) → (scheme, host, port) or None | same(page_url, link) → bool
  State/Effects: none

The whole host has to match, so app.acrne.example is not app.acme.example, and neither is
app.acme.example.evil.example. A host in another alphabet is compared as its xn-- form. Only a leading
"www." is ignored. http is accepted on this computer alone, for testing a sign-in page.
"""

from urllib.parse import urlsplit

LOCAL = {"localhost", "127.0.0.1"}
PORTS = {"https": 443, "http": 80}


def site(url: str) -> tuple[str, str, int] | None:
    """The part of an address that has to match, or None when no password may go there."""
    text = (url or "").strip()
    if "://" not in text and "/" not in text and "." in text:
        text = f"https://{text}"  # the Keychain saves a bare host
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").rstrip(".").encode("idna").decode("ascii")
        port = parts.port or PORTS.get(parts.scheme, 0)
    except (ValueError, UnicodeError):
        return None
    if not host or parts.scheme not in PORTS or (parts.scheme == "http" and host not in LOCAL):
        return None
    return parts.scheme, host.removeprefix("www."), port


def same(page_url: str, link: str) -> bool:
    here = site(page_url)
    return here is not None and here == site(link)


def host(url: str) -> str:
    """The host to show a person, port included when it is not the usual one."""
    parts = site(url)
    if parts is None:
        return ""
    scheme, name, port = parts
    return name if port == PORTS[scheme] else f"{name}:{port}"
