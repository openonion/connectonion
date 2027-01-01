# co tencent-docs

Find, read and create documents in Tencent Docs (腾讯文档).

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co tencent-docs search "预算"                                    # documents and their file_id
co tencent-docs read bLkQdUHejxNj                                # the document's text
co tencent-docs create "会议纪要" --input-file notes.md --yes     # a new document from Markdown
co tencent-docs tools sheet                                      # what else Tencent's server can do, with the inputs
co tencent-docs call <tool> '<inputs as JSON>'                   # use one of those tools
```

`create` and `call` print a preview until you add `--yes`.

## Setup

1. Sign in at <https://docs.qq.com/open/auth/mcp.html> with QQ or WeChat and copy your personal token.
2. `co env set TENCENT_DOCS_TOKEN <token> --secret`

The token opens everything your account can open. `co` sends it to `docs.qq.com` and nowhere else.

## What each command prints

- `search`: Tencent's own JSON. `has_next: true` means there are more documents than shown, so use narrower words.
- `read`: the text alone. `read` takes the `file_id` from `search`, or the document's link.
- `create`: the new `file_id` and its link. Running it twice makes two documents.
- `tools`: names and one line each. With a word, the matching tools with every input they take.
- `call`: the tool's own JSON.

## Adding rows to a sheet

Tencent offers this as a tool, and its public page gives the name without the inputs. Ask the server first:

```bash
co tencent-docs tools sheet
co tencent-docs call batch_update_sheet_range '<the inputs it lists>'
```

`co` compares your inputs with that list before it sends anything. According to Tencent this tool adds rows at the end and overwrites nothing.

## Limits

- A free account has 2,000 calls a day; paid members have 20,000 or 40,000. One command uses a few.
- Some tools need a paid membership. Tencent answers error 400007 for that and also for a used-up day, so the message names both.
- `call` refuses every tool with "delete" in its name. One option there removes a folder with everything in it. Delete at docs.qq.com instead.
- Tencent has renamed tools before. Each command asks for the current list first, and when none fits it says so and sends nothing.

Sources: [server details](https://cloud.tencent.com/developer/mcp/server/11803), [limits](https://docs.qq.com/open/document/mcp/), [error codes](https://docs.qq.com/open/document/mcp/error-code/). Issue [#4246](https://github.com/openonion/connectonion/issues/4246).
