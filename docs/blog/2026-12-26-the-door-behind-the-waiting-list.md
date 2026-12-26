# The door behind the waiting list

*2026-12-26*

"What was the name of that plumber?" is a question for ten years of notes in Evernote, and no agent of ours could look there. The issue for `co evernote` was on hold. Evernote's page for developers said that its server was in development, and offered a waiting list. It gave no address.

That page still says so. Evernote's technical documentation is a different site, and it has moved on: it names the address, says that no key is needed, and that any program may connect if it registers itself while the user signs in. So the command could be written.

```bash
co evernote search "plumber" --notebook Home
co evernote show <note-id>
```

We ran it against a small server built with the Python kit of the protocol that Evernote uses, with the same names for the tools and their inputs. Two things came out of that.

An answer in this protocol can have two halves, a text and a set of fields. Our shared client returns the fields when there are any. For a note, the fields are the tags and the tasks, and the words of the note are in the other half. `co evernote show` prints both.

A new note also needs two calls. The first makes it empty and the second adds the text. When we let the second one fail, an empty note was left behind, and the natural next step would have made another. The command now names the note and says to look at it first.

`co evernote` is experimental. If it cannot find a note that you know is there, write to aaron@openonion.ai with the command.
