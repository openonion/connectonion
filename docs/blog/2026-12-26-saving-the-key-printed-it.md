# Saving the key printed it

*2026-12-26*

Shipping a test version of an iPhone app is a string of small errands: has Apple finished with the build, is Sam in the group, what crashed. Apple has an API for all of them, and `co appstore` puts them in a terminal.

Apple hands out the key for it as a small file, and lets you download that file once. Our own way to keep a secret is `co env set NAME value --secret`. So we made a key for the trial and saved it in the obvious way:

```
$ co env set APPSTORE_PRIVATE_KEY "$(cat AuthKey_TEST.p8)" --secret
No such option: -----BEGIN PRIVATE KEY-----
MIGHAgEA...
```

The file begins with five dashes. The command took it for an option, refused it, and repeated all of it in the error. With an agent at the keyboard, that error goes straight into a conversation with a model.

So the guide and the error messages now give one exact line, which leaves out the first and last line of the file. `co appstore` accepts the key in any shape, and none of its own errors repeat it.

The writes needed care of another kind. Apple keeps one record for each email address in the whole account. A person who already tests one app joins a group of the next one with that record, so `co` looks for it first. Somebody who is already in the group gets no second email.

```bash
co appstore add-tester com.example.app sam@example.com --group "Friends"
```

That prints who would be invited, and says that Apple's email cannot be taken back. `--yes` sends it.

`co appstore` is experimental. If your team's setup breaks it, write to aaron@openonion.ai with the command and what it printed.
