# The asterisks arrived

The docs for `co lark` say that `send` and `reply` read their text as Markdown, so bold arrives bold. From the command line it never did. `co lark send "Ops Room" "**ready**"` delivered the asterisks.

The code that talks to Lark was right, and had tests. It wraps the text in the element Lark renders, unless told `plain`. The command line always told it `plain`.

That made sense for WhatsApp, which has its own marks. There the command translates the Markdown first, then says `plain` so the text is not translated twice. Lark has nothing to translate, so for Lark `plain` meant what it says: send the characters as typed.

Now the command says `plain` only when you pass `--plain`, or when it has already translated the text. `consume`, which posts the answer of a command you give it, had the same fault and the same fix.

The old tests called the Lark code directly, below the line with the mistake. The new ones run the command and look at the request that would leave the machine.
