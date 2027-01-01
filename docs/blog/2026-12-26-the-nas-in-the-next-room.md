# The NAS in the next room

The NAS was a few metres away. `co syno` was sending 93 GB to it by way of Singapore.

That is how QuickConnect works. You type a short name, and Synology passes your files along through a server of its own. It works from any café. It is also slow: 200 MB took more than ten minutes, while the same NAS over the home network took about 80 MB every second.

`co syno` never said which way it was going. Two different agents worked it out for themselves, and each built a private workaround.

Now `co syno upload` and `co syno download` first check whether the NAS is on your own network. If it answers, they talk to it directly. If not, they use the relay as before, and say why. The result names the route, so you can see it in a dry run before you start.

The report also asked for a command that adds any address to a NAS you are already signed in to. We left that out. The first thing such a command does is send your password to the new address, and a typing mistake would send it to a stranger.

So how do we know the thing in the next room is your NAS? Synology gives each NAS a name for its home address, with a certificate that only that NAS holds. We try only those names, and we check the certificate. Another device at the same address cannot pass.

The saved profile stays on the relay, so your laptop still works away from home. We have tested this against made-up answers in the format that other public projects use. We have not yet run it with a real NAS.
