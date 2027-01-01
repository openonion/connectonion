# The tests that borrowed my key

*2026-12-28*

Our unit tests make no network calls and need no account. On a laptop they
passed. When we tried an empty home folder in November, 18 failed, most asking for
an API key.

`import connectonion` reads `~/.co/keys.env`, as it should: that is how a
script finds your account. The tests import connectonion too, before the part
of our setup that gives each test an empty home. So every local run started
with the developer's own key in its environment, and some tests had come to
rely on it. CI sets a made-up key, which kept the difference out of sight.

Nothing was sent anywhere, because a test that opens a network connection
fails. But a test that prints its environment on failure would have printed a
live key.

Now everything that came from that file is taken out before each test runs, and
the test gets the same made-up key CI uses. One new test starts a second run on
a home folder with two pretend live keys and checks that neither shows up.

Tests that call real providers are still opt-in, and still read your keys.
