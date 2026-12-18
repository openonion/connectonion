# PyPI answers a minute late

Twice in a handful of releases, the pipeline published a package and then failed to create the GitHub release for it. `v1.9.2b16` and `v1.9.2b20` both ended in `ArtifactError: cannot read PyPI metadata for <version>: HTTP Error 404` — seconds after the upload had returned success. A minute later the version's JSON was there. A human reran the one failed job and the release appeared, which is how a bug like this survives: the workaround is cheap enough that nobody writes it down until the second time.

The finalize job read `https://pypi.org/pypi/connectonion/<version>/json` exactly once. A completed upload and a served index entry are different things, and nothing in the pipeline knew that. A lag of tens of seconds and a package that would never appear produced the same failure, so the only safe reading of the 404 was "give up".

`recover_published_artifacts()` now reads that JSON through a small `_pypi_metadata()` with a bounded retry: twelve attempts, ten seconds apart, and the same `ArtifactError` carrying the last cause if the version never turns up. The artifact downloads are deliberately not retried. They run only once the metadata lists the files, and bytes on `files.pythonhosted.org` do not change after publish; retrying those would add a second way to wait for something that is already gone.

The test returns 404 twice and then the real metadata, and asserts the recovery read the version three times and still downloaded both files byte for byte. It fails on every run of the old code, which is what makes it useful: the real failure happened on two of a handful of releases and would never reproduce on demand.

Not measured: a real publish against a slow index. Two minutes of retry covers the two observed lags with margin, and an index slower than that still fails the release rather than hanging the pipeline — which is the correct direction to be wrong in, but it is still wrong.
