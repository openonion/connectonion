"""An IPv6 address has no dot, but it is still a complete host."""

from unittest.mock import patch

import pytest

from connectonion.useful_tools.page_fetch import FetchError, _check_public


@pytest.mark.parametrize(
    "address",
    [
        "2606:4700::1111",  # a public IPv6 resolver
        "2001:4860:4860::8888",  # a public recursive resolver
    ],
)
def test_a_public_ipv6_literal_can_be_checked(address):
    # _resolve is the seam the module already uses for tests: no DNS or network
    # here. The literal passes the "complete host name" gate and is then judged
    # by the same is_global check a hostname's addresses go through.
    with patch("connectonion.useful_tools.page_fetch._resolve", return_value=[address]):
        assert _check_public(f"https://[{address}]/") is None


@pytest.mark.parametrize("address", ["::1", "fe80::1", "fd00::1", "::ffff:127.0.0.1"])
def test_private_ipv6_literals_are_still_refused(address):
    with patch("connectonion.useful_tools.page_fetch._resolve", return_value=[address]):
        with pytest.raises(FetchError, match="private address"):
            _check_public(f"https://[{address}]/")


def test_a_hostname_with_a_colon_but_no_dot_is_still_refused():
    # Do not let the literal shortcut turn an incomplete host into a fetchable
    # one: "example:8080" is not an IP address.
    with pytest.raises(FetchError, match="not a public host name"):
        _check_public("https://example:8080/")
