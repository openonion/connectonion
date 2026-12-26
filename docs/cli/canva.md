# co canva

Find a design in your Canva, have Canva make a presentation or a document from your words, and save a design as a file that the next command can post or send.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co canva search "launch poster"                             # ID, title, pages and a link to edit
co canva create "Five slides on our launch, dark background"        # preview; add --yes to make it
co canva create "A one-page brief for the venue" --type doc --yes
co canva export DAFVztcvd9z --output poster.png             # the ending decides: png, jpg, pdf, pptx or gif
```

## Setup, once

Canva lets a program in through an app that you make in your own account.

1. At [canva.com/developers/apps](https://www.canva.com/developers/apps), create an app and choose **Anyone on Canva**. It can stay a draft: Canva reviews it only if you want to publish it.
2. Tick the scopes `design:meta:read`, `design:content:read` and `design:content:write`.
3. Under Outside Canva, add the redirect URL `http://127.0.0.1:3001/oauth/redirect`.
4. Copy the client ID, and generate a client secret.

```bash
co env set CANVA_CLIENT_ID <id>
co env set CANVA_CLIENT_SECRET <secret> --secret
co canva connect                       # prints a link; open it and approve
co canva connect '<address>'           # the whole address of the page you land on, in quotes
```

The page you land on cannot load, because nothing runs at that address. Its address holds the code that `co` needs. The sign-in is stored encrypted and renews itself.

## What it can and cannot make

Canva's API turns words into two kinds of design: a presentation or a document. It makes no posters and no social posts. For those, start the design in Canva, then use `co canva export`.

`create` uses the AI credits of your Canva plan, so it prints a preview until you add `--yes`. If Canva takes longer than `--wait` (300 seconds), it goes on without `co`: look with `co canva search`, because a second `create` makes a second design. Canva calls this part of its API a preview, so it may change.

## Exports

- One page is one file. For a design with more pages, `png` and `jpg` give one file each: `deck-1.png`, `deck-2.png`.
- A file that is already there is kept unless you add `--yes`.
- A design with paid elements may need a paid plan to export. Canva's own reason is printed.
- Canva allows 500 exports a day for each user.

Not included: editing or deleting a design, uploading pictures, filling in brand templates (Canva Enterprise), and video.

Sources: [Canva's API](https://www.canva.dev/docs/connect/), [sign-in](https://www.canva.dev/docs/connect/authentication/), [who can use an app](https://www.canva.dev/docs/connect/quickstart/), [draft apps](https://www.canva.dev/blog/developers/canva-and-coding-agents-platforms/). Issue: [#4263](https://github.com/openonion/connectonion/issues/4263).
