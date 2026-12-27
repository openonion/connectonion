# The tag that left first

On December 27, two people's work was heading for the same preview, 1.9.9a11. One was a new experimental command, `co sandbox`. The other was four fixes, and the one we cared about most was for `co handoff open`: it left the sender's files behind and could not start Claude Code.

The sandbox change reached the release branch at 22:16. Fifteen seconds later the tag was pushed. The four fixes were in a pull request whose tests were still running. They were merged at 22:39, and by then the package had been on PyPI for a quarter of an hour.

Nothing failed. The tag's own checks were green, because the commit it pointed to was fine. The release branch was green too, and its notes said that `co handoff open` was repaired in 1.9.9a11. Anyone reading the branch would have believed it. Only the published package said otherwise.

We found out by a boring step. After merging, we compared the branch with the exact commit that had been tested, and expected no difference. There were 16 files and 1,151 lines. Looking for where they came from led to the tag, and asking git whether the tag contained the four fixes gave a short answer: no.

PyPI never takes the same version number twice, so 1.9.9a11 stays as it is, and its notes again describe what was published. 1.9.9a12 is the same package with the four fixes.

A branch tells you what the next release will have. To know what people have already installed, ask the tag.
