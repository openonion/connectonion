# Two test people, one real handoff

"Did you test handoff? Does it work?" I could point at unit tests and green CI. I could not point at one handoff that had gone from a sender to a recipient.

So I made two people, Test Alice and Test Bob, each with their own ConnectOnion identity, and gave Alice a small temperature converter to pass on. The first real `co handoff send` ended in a traceback.

The report at the top of a handoff was always written by ConnectOnion's default model, and that model was down. The step just before it, which looks for private sentences, already used the sender's own Claude Code or Codex. The report now does too.

No agent was signed in where I ran this, so a stand-in answered the two model steps. After that, Bob's side was right the first time. The bundle he got was the one Alice approved. A GBK file and a Latin-1 file arrived byte for byte. His patch applied on her side and its test passed.

Then I compared the folders, and one file was missing: `with space 中文.txt`. Git prints a name like that in quotes, with the Chinese escaped. We passed the quoted text back to git, which found no such file, and the handoff left without it. Nothing said so.

The one that worried me most came from a plainer session. Alice changed her converter, then opened a second repository only to read it. The handoff took its code from the last place she had looked. It sent `wip.py`, somebody else's unfinished file, and left her converter behind. Now the code comes from the repository the session changed, and one it only read stays home.

The mocks had agreed with the code each time, because the same assumptions had written both. A mock never had a second repository open, or a file with a Chinese name.

I sent it again on the fixed build. Every file matched, and none of the private details I had planted reached Bob. A signed-in Claude Code or Codex picking up the work at the other end is the part I still have not seen.
