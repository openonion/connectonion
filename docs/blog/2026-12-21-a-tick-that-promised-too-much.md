# A tick that promised too much

While installing 1.9.9a5 on a real machine, `co whatsapp check` said the listener on 1.9.9a1 would restart itself within a minute. Two minutes later the same process was still running. It had been started from a separate venv. Its self-update check compared itself with the co in that venv, which was still 1.9.9a1, so it never saw anything newer. The promise was only true for a listener started from this install.

The same listener had logged nothing for 34 hours, and `check` gave it a green tick. In October a WhatsApp and a Lark listener had both stayed "connected" for 17 hours with nothing arriving. The tick reported that the socket was up. It never asked whether anything was getting through.

Now each listener writes down the environment it imports co from. `check` promises a restart only when that matches this install, and otherwise names the other install and gives `listen --restart`. When a listener has run for 12 hours with nothing new in `received.jsonl`, `check` says how long it has been quiet. It doesn't call this a failure, because some accounts really are quiet for that long. It only tells you what it can't vouch for.

The same review turned up a Lark reply that went to the first person the contact search returned. Two colleagues with the same name were enough to send it to the wrong one. Now a search with several results sends only to the person whose email is on the draft. If there is no single match, nothing is sent, and the owner is told why.
