# The question goes to whoever is asking

*2026-12-26*

Someone sitting in Codex asks it to run a script. The script has one `llm_do` in
it, a summary of a log file. Until today that line went out to our gateway, to
Gemini, and came off the person's ConnectOnion credits. The model they had
already paid for that month was the one running the script.

An `llm_do` that names no model now asks the agent that is running it. Codex and
Claude Code each leave a session variable in the shells they open. `co handoff`
was already reading those two, so both features now share the same small
function.

Most of the work was deciding when not to do this. A Host started from a Claude
Code window keeps that window's variables for as long as it runs, and it may be
answering other people. A side call there would have started `claude` on the
owner's plan for a stranger's message. So while one of our own agents is
running, its side calls stay on our default model.

The second case was a script that already worked. `temperature=0.9` means
nothing to `codex exec`, and an error there would have broken a line nobody had
touched. A call with any option keeps the old default. So does a machine where
the desktop app is open but the command was never installed or signed in.

The third was a failure. When the person's plan is used up, moving on to a paid
model would hide the thing they need to know. The call stops and says which
model to name if they want another one.

It is slower. Each question starts a new process, so a script with a hundred
small questions should still name an API model.

We ran the real `codex` 0.180.0 and `claude` 2.1.358 against a stand-in for
their model servers, with no account signed in to either company. Both returned
plain text and a filled-in Pydantic model. A real answer on a real plan is the
part still to be tried.
