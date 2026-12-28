# The notes went and the code stayed

Before a release we hand a small job from one test account to another and let a real coding agent finish it. This time the sender wrote a notes file: finish `total()` in `orders.py`, check it on the attached CSV, the code is in this repository. Then `co handoff send --from-file notes.md --file order5.csv`.

The other side accepted, saved the CSV, and stopped. Its folder was empty. It wrote back to ask for the code.

Nothing had gone wrong, strictly. A handoff drafted from a coding session knows which repository the session worked in, so unpushed work can travel with it. A notes file knows nothing. The preview even had the line "No code goes with this handoff", in the middle of the text the recipient would see, worded for them.

`send` now tells the sender. If you draft from notes while standing in a git repository, it says the code stays behind and names three ways to send it: push it and name the branch, attach the files, or draft from the session that did the work. With `--no-code` it says nothing, because you already decided.
