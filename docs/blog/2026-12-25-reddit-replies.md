# Did Reddit accept the reply?

*2026-12-25*

A script posts a reply, gets HTTP 200 and moves on. The thread stays
unchanged. Reddit can put the reason it refused the comment in the
response body, under `json.errors`.

We put that response in an offline test for `co reddit`. A refusal has
to reach the person at the terminal as an error. Retrying the write
automatically could leave two copies if the first one went through.

There is an earlier mistake we can catch before sending anything.
A post and a comment can share the same short ID. Run
`co reddit reply t1_def456 --text "Thanks"` to preview a reply to a
comment. Use `co reddit comment t3_abc123 --text "Thanks"` for a
top-level comment. Check the target before adding `--yes`.
