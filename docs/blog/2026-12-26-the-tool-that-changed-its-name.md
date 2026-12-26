# The tool that changed its name

*2026-12-26*

Many teams in China keep their documents in Tencent Docs. Tencent runs a server there that agents can talk to, and its page lists the tools by name: `search_space_file` to search, `create_smartcanvas_by_markdown` to create. We planned to write those names into `co tencent-docs`.

Then we read two open-source programs that use the same server. One of them searches with `manage.search_file` and creates with `create_smartcanvas_by_mdx`. The names had moved, and a command built from the page alone would have broken on the day it shipped.

The page has a sentence for this: take the names from the server's own list. Every server of this kind can be asked which tools it has and which inputs each one takes. So `co tencent-docs` asks first. It knows an older and a newer name for searching and for creating, and uses one only if the server offers it with the inputs we are about to send. When none fits, it sends nothing and says how to look at the list.

Adding rows to a sheet taught the same thing. The page names the tool and leaves out its inputs. We did not guess them. `co tencent-docs tools sheet` prints them, and `call` checks yours against them:

```bash
co tencent-docs search "budget"
co tencent-docs read <file-id>
co tencent-docs create "Meeting notes" --input-file notes.md --yes
```

One error stayed awkward. On one Tencent page, 400007 means a paid membership is needed. On another it means too many calls. The message now says both, with a way to find out which.

`co tencent-docs` is experimental. If a name has moved again, write to aaron@openonion.ai with the command and what it printed.
