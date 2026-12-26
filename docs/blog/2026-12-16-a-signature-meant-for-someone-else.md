# A signature meant for someone else

Every frame that opens a connection to an agent is signed, and the signature covers who it is for. CONNECT has carried a `to` for months: a CONNECT captured on its way to one agent is refused by every other one, because the signed recipient does not match.

Two kinds of message were left out. Admin requests and ONBOARD_SUBMIT were checked for a valid signature and nothing more (#3565). An admin request is one-use, but only in the ledger of the host that saw it. If you are an admin of two agents, a request you signed for one could be sent to the other and it would be accepted. ONBOARD_SUBMIT had no replay check at all. A captured submit with a working invite code could be sent again for five minutes, and an invite that grants a level made each replay worth more.

Now a submit works once, the same as CONNECT and the admin routes. Any onboard or admin message that names a recipient is refused by an agent that is not that recipient. The check runs before the signature is recorded, so a request sent to the wrong place does not use up the signature at the right one. The Python client now signs `to` when it onboards.

One part is still open. A message that names no recipient is still accepted, because the TypeScript SDK and older clients do not sign one yet, and refusing them would lock people out of their own agents. Requiring `to` everywhere is the next step, once every client sends it. Signed admin GETs are the same: their payload is rebuilt from the method, path and timestamp alone, so binding them needs the same coordinated client change.
