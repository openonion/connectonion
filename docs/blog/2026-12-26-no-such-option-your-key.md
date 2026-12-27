# No such option: your private key

Apple hands you a private key as a small text file. Its first line is `-----BEGIN PRIVATE KEY-----`. One of our new commands needed such a key, so it was saved the way every other key is saved, with `co env set`.

The command refused. Worse was what it printed: "No such option:" followed by the key, on the screen, where a terminal keeps it and a log may copy it.

Nobody wrote that line. The library that reads our command lines sees a word that starts with a dash and takes it for a flag. When it does not know the flag, it says which one. That is kind for `--jsno` and terrible for a secret.

Letting dashes through was the easy half. The other half was finding the rest of the messages that repeat what they were given. Forget the quotes around a value with spaces, and the error listed the leftover words. Swap the name and the value, and the error quoted the "name", which was the secret.

So `co env set` now takes such a key as it is, and when it refuses, it says what it expected and leaves out what it got. A mistyped `--secrt` is still caught, because saving that as somebody's key would be its own quiet disaster.

This was tried with made-up keys only. An error message is output too, and a command that handles secrets has to choose its words there as well.
