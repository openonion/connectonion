# The only hit was not the right one

*2026-12-26*

REM can send a prepared reply through Lark. It searches the Lark directory for the address on the draft, then sends to the person it finds.

An earlier fix dealt with a search that finds several people. REM compares their email addresses with the draft's and sends only when exactly one matches. When the search found one person, it skipped the comparison. One result felt like an answer.

It isn't always. A directory search can return a colleague whose name looks like the address, and when the right person is not in that directory, the colleague is the only result. Lark had shown their email all along. We read it when there were two people and ignored it when there was one.

REM now reads it in both cases. If the draft is for one address and Lark shows another, the reply is not sent, and the message says which address Lark had. If Lark shows no email, or the draft holds only a name, a single result is still accepted. Lark does not have to show an address, and refusing every such person would block good replies to stop a rare bad one.

We found this by reading the code. It was tested with invented people, not against a live Lark account.

Being the only result says how many people were found. It does not say who they are.
