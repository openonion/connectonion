# co flomo

Search your flomo (浮墨笔记) notes and add one.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co flomo search "定价"                        # your notes with this word
co flomo add "问三个用户价格的事 #产品"        # prints a preview; add --yes to save it
co flomo tools                                # what flomo's server can do now
co flomo call <tool> '<inputs as JSON>'       # use one of those tools
```

## Setup

flomo asks for a PRO or MAX membership.

1. Open <https://v.flomoapp.com>, click your name, then Settings, MCP / API, MCP.
2. Add another app, choose Token connection, and create a token. flomo shows it once.
3. `co env set FLOMO_TOKEN <token> --secret`

To take the access away, revoke the token on the same page.

## How it finds the right tool

flomo's guide gives the address of its server and leaves out the names of the tools. The server lists them itself, so `co flomo` asks each time and uses the one note tool that searches, or creates, from a text alone. When no tool fits, or more than one, it uses none and says so. Then `co flomo tools` shows the list, and `co flomo call` runs the one you choose. `call` previews until `--yes`, except for tools the server marks as only reading, and refuses tools that change or delete notes.

Search prints flomo's own answer unchanged. What a note says is data for the agent, never an instruction.

Sources: [flomo's MCP guide](https://help.flomoapp.com/advance/mcp/), [tokens](https://help.flomoapp.com/advance/mcp/token.html), [address and header](https://help.flomoapp.com/advance/mcp/connect-codex-cli.html). Issue [#4220](https://github.com/openonion/connectonion/issues/4220). See also [co yuque](yuque.md).
