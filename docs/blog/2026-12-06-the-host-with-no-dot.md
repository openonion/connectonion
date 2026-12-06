# The host with no dot

`web_fetch` refuses private addresses because an agent reads URLs from pages it
was told to read; a page can ask it to fetch `169.254.169.254` or a service on
localhost. The first gate was a shape check: no dot in the host means it cannot
be a public host name.

That is true of DNS names. It is not true of an IPv6 literal. `urlparse()` also
strips the brackets, so `https://[2606:4700::1111]/` arrived as a host without a
dot and was rejected as "not a public host name" before the address was ever
examined. A public IPv6-only site was unreachable through the tool, even though
the private-address check directly below would have allowed it.

Now a host containing `:` is first tried as an IP literal. If it parses as
IPv6, the dot rule does not apply; the existing `is_global` check still decides
whether the address may be fetched. Loopback (`::1`), link-local (`fe80::1`),
unique-local (`fd00::1`) and IPv4-mapped loopback (`::ffff:127.0.0.1`) are all
still refused. A string like `example:8080` is not an IP literal and is still
refused by the dot rule.

Verified with the new tests plus the existing `test_page_fetch.py`: **21
passed**. Against the old check, the two public-literal cases failed with "not
a public host name".
