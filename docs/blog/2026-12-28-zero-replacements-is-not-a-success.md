# Zero replacements is not a success

`co gdocs` could add text to the end of a document and nothing else. An agent with a letter template could not fill in the name. Now it can:

```bash
co gdocs replace <document-id> "{{NAME}}" "Alice" --yes
```

`co gslides` already had this command, so we copied how it worked, and tried it on a real presentation first. We asked it to replace a placeholder that was not there. It printed some JSON and exited 0.

Google answers 200 whether it changed ten places or none. The only sign is a count, `occurrencesChanged`, and when the count is zero Google leaves it out. An agent that misspells `{{NAME}}` would be told that all went well, and the letter would go out with the braces in it.

Both commands now exit 1 when nothing matched. They name the text they looked for and the command that shows what the document really says.

The first version of that message also said a match cannot run over a line break. We tried it on the test document, and it can. We took the sentence out.
