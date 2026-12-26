# The draft that would have been public

*2026-12-26*

Of the five Chinese developer blogs we looked at, cnblogs (博客园) was the only one where we found an official way for an ordinary account to publish through an API. The site prints the class its server reads, in C#. Two lines of it decided how `co cnblogs` works:

```csharp
public bool IsPublished { get; set; } = true;
public bool IsAigc { get; set; } = false
```

Send nothing about it, and the post is public and carries no AI label.

We copied that class into a small ASP.NET server and sent it a labelled draft with the two names misspelt, `is_published` and `is_aigc`. The server answered `"success": true`. What it had read was a public post without a label. A field it does not know is no error to it.

An agent that writes this request by hand gets one chance to spell them right. So `co cnblogs` sends both fields every time, and the preview says in words what each will do: who sees the post, and that it will carry no AI label unless you add `--ai`.

```bash
co cnblogs post ./post.md
co cnblogs post ./post.md --draft --yes
```

The same care goes to what comes after. People at cnblogs review a post before others can read it, and until then its address can answer 404. An agent that sees a 404 may well try again, and then there are two. The result says to ask `co cnblogs status` and to leave it at one.

`co cnblogs` is experimental. If a post comes out differently from its preview, write to aaron@openonion.ai with the command and what you saw.
