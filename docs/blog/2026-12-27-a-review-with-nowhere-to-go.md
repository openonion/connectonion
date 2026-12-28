# A review with nowhere to go

The review workflow read a pull request, paid a model to think about it, and wrote its findings. Then it tried to post them, and GitHub said no. The job log held one sentence: the request failed with HTTP 403. The review was thrown away with the machine that wrote it.

It happened again two days later, with a different model. The model was never the problem. The workflow had permission to write on issues, and GitHub treats a pull request as an issue in most places. The job log shows the other half: read access to pull requests, and nothing more. The workflow now asks for write access there as well.

That is our reading of two failed runs, and only the next real run can confirm it. So the log had to get better too. GitHub sends a short reason with every refusal, and a header naming the permissions the request would have accepted. We were dropping both. The error now carries them on one line, cut short, and leaves the rest of the answer out, because the rest can repeat a private review.
