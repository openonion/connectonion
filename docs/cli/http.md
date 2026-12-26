# co http

Call any HTTP API with a saved key, without the key ever showing in a command or an answer.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co env set ACME_API_KEY <value> --secret              # a person saves the key once
co http allow ACME_API_KEY api.acme.com --as bearer   # this key, only for this host
co http get https://api.acme.com/v1/orders            # the key is added on the way out
co http post https://api.acme.com/v1/orders --input-file order.json          # preview
co http post https://api.acme.com/v1/orders --input-file order.json --yes    # send
co http keys                                          # which key goes where, by name
co http forget ACME_API_KEY                           # stop sending it
```

`put`, `patch` and `delete` work like `post`. When `co` has a command of its own for a service, use that one.

## How the API wants its key

The API's documentation says which form it takes:

| `--as` | What is sent |
|---|---|
| `bearer` | `Authorization: Bearer <key>` |
| `basic` | `Authorization: Basic ...`, from a key alone or from `user:password` saved as one value |
| `header:X-API-Key` | a header with that name |
| `query:api_key` | `?api_key=<key>` at the end of the address |

`--header "Notion-Version: 2022-06-28"` adds any other header, and can be repeated. It refuses `Authorization`, `Cookie` and `Host`.

## One key, one host

- A key goes to the exact scheme, host and port that it was allowed for. A host has one key, and allowing another replaces it.
- Plain `http://` is only for a server on your own computer or network.
- When a `get` is redirected to another host, it goes on without the key and without your headers, and a `note` says where the answer came from. If the new address has the key written into it, `co` stops and sends nothing there.
- `post`, `put`, `patch` and `delete` follow no redirect. They are sent once and never repeated, also after a timeout.

## What it prints

```json
{"status": 200, "type": "application/json", "key_sent": "ACME_API_KEY", "body": {"orders": 3}}
```

When the server repeats the key, the answer shows `[ACME_API_KEY]` in its place. That covers the key as it is, and as JSON, HTML, a web address and base64 write it. A server that rewrites the key in some other way, such as backwards, is not caught.

An answer over 20 KB, and anything that is not text, goes to a new file named `http-<time>` in the current folder. The command prints its path, its size and how it begins. An answer over 300 MB is stopped.

## Limits

This keeps a key out of the conversation, the log and the shell history. It is not a wall: a program that runs on the same computer can still read the saved settings.

Bodies are JSON. Form fields and file uploads are not included, and `co http` signs in nowhere: it needs a key that exists already.

Sources: [HTTP authentication](https://www.rfc-editor.org/rfc/rfc9110#section-11), [Bearer tokens](https://www.rfc-editor.org/rfc/rfc6750), [curl's `--location`](https://curl.se/docs/manpage.html#-L). Issue [#4314](https://github.com/openonion/connectonion/issues/4314).
