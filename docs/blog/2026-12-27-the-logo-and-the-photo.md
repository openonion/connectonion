# The logo and the photo

Alice asks her agent what Bob sent. `co gmail read` printed From, To, Subject, Date and the text. It did not say that Carol was copied or that a quote was attached. An agent that reads "see attached" and sees no attachment can only guess.

Printing the names of the files looked like the easy half. Mail marks each part as an attachment or as inline, so we meant to leave out the inline ones, which are the logos in people's signatures.

Then we asked who else says inline. A phone can send a photo that way, so that it shows below the words. By that rule the logo and the photo are the same thing, and the photo is the reason the mail was written.

The difference is in the text. A logo is there because the text of the mail shows it: the HTML names it by its id. Nothing names the photo. So `read` now asks whether the text shows the picture, and lists every file that it does not. Cc is there as well, and `--thread` prints the whole conversation in the same form.

The mails in the tests are made up, with one logo and one photo. We have not yet run this on a real mailbox, where some program will surely have a third way.
