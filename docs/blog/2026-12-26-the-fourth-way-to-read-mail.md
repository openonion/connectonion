# The fourth way to read mail

*2026-12-26*

With the network off, `co email read 7` says "Could not reach the email service. Check your connection and retry." With the network off, `co email inbox` printed a screen of Python ending in a connection error. Asking for the attachments of a mail that does not exist did the same, and so did downloading a file you had already downloaded.

The sentence existed. Somebody had written it once, for reading a single mail, and used it for sent mail as well. The inbox is the command people type first, and it was the one without it.

It is easy to see how that happens. The helper only printed the sentence. Each command then had to remember to catch the failure, call the helper, name the next command and stop with an error code. Two commands had copied those lines correctly. The other three had none, and nothing in the code looked wrong until the network was gone.

The helper now does all of it: it says why, names the next command and stops. A command only has to hand it the failure, which leaves less to copy and less to forget.

We tried each command with a faked mail service: offline, with an ID that is not there, and with the same download twice.
