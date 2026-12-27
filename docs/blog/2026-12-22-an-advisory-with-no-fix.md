# An advisory with no fix

Every pull request runs a `lockfile` job. It exports the locked dependencies and runs `pip-audit --strict` on them, so a known vulnerability in anything we ship fails the build. That rule is meant to make us upgrade, and usually upgrading is all it takes.

On 22 December it failed on every open pull request at once, over one advisory: CVE-2026-137940, filed against pillow 13.0.0. We already lock the newest pillow on PyPI, and the advisory lists no fixed version. No change to the lock can clear it. Until pillow ships a fix, the job could only ever be red, and a check that is always red stops telling anyone anything.

So the audit now ignores that one ID, `--ignore-vuln CVE-2026-137940`, with a comment beside it saying to drop the line once PyPI has a fixed pillow. Every other advisory still fails the job, and so would a new one against pillow. We ignore a single ID rather than turning off `--strict`, so this exception covers one advisory and nothing else.
