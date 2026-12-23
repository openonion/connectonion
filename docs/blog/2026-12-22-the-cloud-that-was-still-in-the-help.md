# The cloud that was still in the help

ConnectOnion Cloud closed on December 21. We no longer host agents. Yours runs on a server you own.

The server knew that. The command line didn't. On the 22nd, `co deploy --help` still said "Deploy to ConnectOnion Cloud." If you believed it, the command packed your project, printed "Deploying to ConnectOnion Cloud...", uploaded everything, and only then came back with a refusal. You had done nothing wrong, and you found out last.

Turning a service off is one change. Everything that points at it is many: a help line, a progress message, two "deploy it when it works" tips printed after creating a project, a list in `co status` that could only ever say "none", a prompt that taught `co ai` to recommend it, and four pages of docs.

Now `co deploy` tells you before it touches your files, and gives you the two steps that work:

`co server add prod --ssh you@your-server`

`co deploy --to prod`

If you already have a server registered, it skips the first and names yours.

The old options, `--template`, `--skills` and `--name`, still exist for now. They tell you they went away with Cloud, which is kinder to an old script than "no such option". They go in the next major version.
