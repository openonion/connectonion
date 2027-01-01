# A browser per folder

`co browser` keeps one browser open and drives it from the shell. Its logins live in one profile. If a script should not touch those logins, it needs a profile of its own, and until now that took two environment variables: one for the folder, one for the socket the background process listens on.

The second is easy to miss. Set only the folder while a browser is already running, and the command reaches that browser, with its old profile. Nothing tells you the folder was ignored.

So the new `--profile-dir` sets both. The socket is worked out from the folder, and each folder gets its own background process:

```bash
co browser --profile-dir ~/robot -t work go_to example.com
co browser --profile-dir ~/robot close
```

To check it, we opened two folders side by side in real Chrome. A small local page set a cookie in the first. When we loaded the page again in both, the first said `who=alice` and the second said `none`.

You have to give the option each time, on `close` too. Without it you are talking to your usual browser. We could have remembered the last folder used, but then a command would do different things depending on what somebody ran before it.
