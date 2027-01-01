# co beehiiv

Turn a file into a draft newsletter on beehiiv, and read how earlier posts did.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co beehiiv posts                     # newest first; --status draft for drafts only
co beehiiv draft "What shipped in December" --input-file post.md
co beehiiv draft "What shipped in December" --input-file post.md --yes
co beehiiv stats post_1a2b3c4d       # opens, clicks, unsubscribes, web views, clicks for each link
```

## Setup

In beehiiv, open Settings > API and create a key. Let it read publications and posts, and write posts if you want `draft`. Then save it:

```bash
co env set BEEHIIV_API_KEY <key> --secret
```

`draft` needs beehiiv's Pro or Enterprise plan. When the plan or the key does not allow it, the command says so and nothing is made.

A key that reaches several publications needs `--publication pub_...`. Without it, the command lists them.

## Writing a draft

`draft` prints a preview until you add `--yes`. With `--yes` it creates the post as a draft, waits until beehiiv has built it, and prints the link to beehiiv's own preview.

`co beehiiv` has no command that publishes, schedules or mails a post. Open the draft in beehiiv, choose who gets it, and publish it there.

- `--input-file` takes Markdown, or HTML when the name ends in `.html`. Headings, lists, links, tables and code are kept.
- beehiiv normally shows the title above the post, so leave it out of the file.
- Pictures need an `https://` address. A picture that exists only on your computer is refused, because readers would see an empty box.
- beehiiv removes `<style>` tags. Use inline styles in HTML.

## Reading numbers

`stats` prints `email` and `web` totals as beehiiv sends them. `open_rate` and `click_rate` are percentages. For each link, `clicks` counts every click and `people` counts each reader once. A draft has no numbers yet. There are no names or addresses in the output.

## Not included

Publishing, scheduling, subscribers, segments, automations, and editing a draft that exists.

Issue: [#4267](https://github.com/openonion/connectonion/issues/4267). Sources: [create post](https://developers.beehiiv.com/api-reference/posts/create), [get post](https://developers.beehiiv.com/api-reference/posts/show), [API keys](https://developers.beehiiv.com/welcome/create-an-api-key).
