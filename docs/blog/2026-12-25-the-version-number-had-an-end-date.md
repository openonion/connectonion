# The version number had an end date

`co linkedin post` sends LinkedIn a header that names the version of the API it was written for. Ours said `202511`, which means November 2025. LinkedIn keeps each version for about a year. Its migration page gives the end date for that one as November 16, 2026, so from that day the command was asking for something LinkedIn says it no longer serves.

No test failed. The tests replace LinkedIn with a stand-in, and a stand-in accepts any version. We found it while listing what each existing connection was missing, by reading the provider's page next to our code.

The header now says `202611`, which LinkedIn lists as active until November 16, 2027. A comment beside the number gives that date and the page it came from, because it will need changing again.

Reading that page led to a second problem. LinkedIn treats the text of a post as a small markup language. Brackets, underscores, asterisks, `@` and a few others are commands to it, and a backslash in front makes them ordinary characters. We sent the text as typed. A post saying "Shipped (finally)" contained two characters LinkedIn asks callers to escape. Its documentation does not say what happens when they are not escaped, so we don't know what a reader would have seen. They are escaped now, and `#agents` is left alone so it stays a hashtag. The preview still shows the words as you typed them.

The third fix is small. A successful post used to print `{"status": 201}` and nothing else, which leaves an agent unable to say what it published. LinkedIn returns the new post's ID in a response header, and the command now prints it.

This has been tested against a stand-in only. Trying it for real publishes something on a person's profile, so the first real post belongs to someone who has something to say.
