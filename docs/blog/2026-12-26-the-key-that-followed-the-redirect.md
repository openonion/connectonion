# The key that followed the redirect

*2026-12-26*

An agent can call any API with `curl`, as long as it writes the key into the command. From then on the key sits in the conversation, the log and the shell history.

`co http` lets the agent write a name instead. A person saves the key, `co http allow ACME_API_KEY api.acme.com` says where it may go, and `co` adds it on the way out.

Hiding a key is only half of it. We wrote two small servers and had the first one redirect to the second. Then we asked `curl -L` to follow, with a made-up key in a header called `X-Api-Key`. The second server printed it back:

```json
{"Host": "127.0.0.1:8462", "User-Agent": "curl/8.5.0", "Accept": "*/*", "X-Api-Key": "made-up-key-1"}
```

Curl drops an `Authorization` header when the host changes. It cannot know that `X-Api-Key` holds a secret too. The Python library under `co` did the same.

So `co http` follows redirects itself. When the host changes, the key and every extra header stay behind, and the answer says so. One more case turned up while trying it: some APIs take the key in the address, and a server can copy that whole address into the redirect. The key then travels without anybody adding it. `co http` looks for it there and stops.

We also made a server repeat the key as plain text, JSON, HTML, a web address and base64, and searched everything the command had printed and saved. One 100 MB answer held the key on every line. The file on disk holds its name on every line.

This keeps a key out of sight. A program on the same computer can still open the settings file, and the help says that.

`co http` is experimental. If you ever see a key in its output, write to aaron@openonion.ai with the command, and leave the key out.
