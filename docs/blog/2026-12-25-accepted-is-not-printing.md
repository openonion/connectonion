# Accepted is not printing

An agent can design a bracket. Getting it onto a 3D printer takes a person, who opens a web page, picks the file and presses Print. OctoPrint already puts a local API in front of the printer, so `co octoprint` uses it: send the sliced file, print it, watch it, pause it, cancel it.

OctoPrint carries a virtual printer for its own developers. We installed 2.0.3, connected it and sent it a small file.

Starting a print looks like one request. OctoPrint answers it with HTTP 204, which carries no body and means the request was accepted. The printer has its own opinion. It may still be connecting, or waiting for something. So `print` asks for the job straight afterwards, for up to fifteen seconds, and prints it only when the state says the job is running. If it never does, the command fails and says what the printer reports instead.

Pausing taught us the same thing again. We paused, got an answer that said "Pausing", and resumed at once. OctoPrint accepted the resume. The printer finished its move, settled into the pause, and stayed there. Our first version printed that and exited as if all was well. Now pause, resume and cancel each wait for the state they asked for, and say so when it does not come.

An upload that would replace a file of the same name stops and tells you. Printing and cancelling show a preview until `--yes`, and the preview says what is about to happen: the printer heats up, the bed must be clear, and which command stops it. The agent decides whether that is worth asking someone about.

`co octoprint` is experimental. If your printer does something it does not expect, we want to hear about it. [Open an issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.
