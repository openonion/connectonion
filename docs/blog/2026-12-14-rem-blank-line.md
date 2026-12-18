# The blank line that counted twice

The review stopped at 15 of 16 citations. The reviewer had checked the missing one three times. I could see all three attempts in the saved notes.

The message was 19 characters long, including a blank line. That length mattered. For a longer message, the reviewer can quote a continuous span of 20 characters. For anything shorter, we ask for the entire message.

We had also asked the reviewer to write one verdict per line.

Consider a fictional message.

```text
See you

at six
```

The first attempt put the whole message on one line as a JSON string. The checker compared the backslashes and the letters that followed them with real line breaks. On the next attempt the reviewer copied the original literally. The checker stopped reading after “See you”.

Replacing every run of whitespace with a space would be easy. It would also accept a quote someone had edited. Instead we read the JSON string before measuring the span. For older notes we can follow a literal quote across lines, stopping before another verdict begins.

We ran both checkers against the same saved notes. The old one counted 15 citations. The new one counted 16. Then we deleted a blank line from a test quote. The check failed, just as it should.
