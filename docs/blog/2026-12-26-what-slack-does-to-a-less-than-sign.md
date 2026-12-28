# What Slack does to a less-than sign

*2026-12-26*

Somebody writes in Slack: "if a < b && c, see the doc". The last two words are a link. Your agent, reading the same message through `co slack history`, got `if a &lt; b &amp;&amp; c see <https://x.com/a|the doc>`.

Slack stores messages that way. It uses angle brackets for its own links and mentions, so the ones people type are written as `&lt;` and `&gt;`. We had taken care of the mentions, because a line that starts with `<@U0BOB00001>` is plainly not for people. The rest looked like odd typing and stayed.

A model mostly understands it anyway. That makes it easy to overlook, and it is no reason to leave it. If the message is a shell command, `&amp;&amp;` pasted into a terminal does something else than `&&`.

Turning it back has an order. Links first, symbols last, and only once. Otherwise a person who typed the characters `<https://x.com>` to explain something would have their words turned into a link. The same goes for an address with `&` in it.

A link shows its label and its address. When the label says x.com and the address is somewhere else, that matters, to an agent as much as to you.

We tried it with messages made up to look like Slack's, not with a live workspace.

Copying what a service sends you is easy. Saying what the person wrote takes knowing how the service writes.
