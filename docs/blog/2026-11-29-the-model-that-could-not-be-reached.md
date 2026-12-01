# The model that could not be reached

REM had a quiet way of accepting an impossible request. The notebook's config could name
`ollama/deepseek-v4.1-flash:cloud` while the runner was still Codex, which runs on its own model
catalogue and cannot reach an Ollama endpoint at all. Nothing refused the save. The failure arrived
hours later, at 01:00, in an unattended night run, with no one watching and no sentence saying which
of the many settings was wrong.

The reason it was possible is that two surfaces had learned the same spelling separately. `co ai`
already knew how to run `ollama/<model>`; REM did not discover providers, did not validate a model,
and had no way to tell the owner that a provider was not connected. So a model id was a string that
either worked or did not, and the place where it did not was a log file.

The fix moves the knowledge into one registry shared by both surfaces: an id, the model-id prefix,
the endpoint, where the credential comes from, and how the model list is obtained. `co rem models`
then asks each provider once and prints what it found, with the one command that connects the ones
that are not there yet. Save-time validation uses the same registry, and a refusal names the fix
rather than an error code:

```
Error: models.level1 ollama/deepseek-v4.1-flash:cloud: runner codex runs on its own model
catalogue and cannot reach ollama; only runner coai can. Save both:
`co rem config set runner coai models.level1 ollama/deepseek-v4.1-flash:cloud`
```

The config file was byte-identical after that refusal — a refusal that changes half a setting would
be worse than the failure it prevents. The issue suggested `co auth openai` as the remedy for an
unconnected provider; `co auth` does not accept that provider, and REM does not start logins of its
own, so the message names `co env set <KEY> <key>`, the same shape `doctor` already prints. The
deviation is written down rather than smoothed over.

The tests caught the cheap half: 24 new unit tests and the help contract, plus the REM suites that
touch config, status and the night run. The expensive half — the full `-k rem` sweep — was stopped
at 23 % with no failures, which is not the same as green, and the PR says so.
