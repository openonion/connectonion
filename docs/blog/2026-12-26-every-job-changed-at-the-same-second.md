# Every job changed at the same second

*2026-12-26*

Looking for work means opening the same career pages every week and trying to remember what was there last time. `co jobs` follows the companies you name and shows an opening once, when it is new.

Many companies publish their jobs through Greenhouse, and its public list gives each job a field called `updated_at`. That looked like the way to find what is new. Then we read GitLab's board. We looked at eight jobs, published between July and the end of October. All eight had been updated at 15:25:07 on 6 November. Something had touched them all together, so a tool that trusted this field would have announced jobs from July as news.

So `co jobs` remembers which openings it has shown, and prints the ones it has not:

```bash
co jobs add https://job-boards.greenhouse.io/gitlab
co jobs new --match engineer
```

Openings that do not fit your words stay new, so a later search with other words still finds them.

The board also moved while we worked. One of the eight jobs was gone when we asked for it by its number. Another had lost Australia from its locations. A saved list gets old quickly, and `show` says when a job is closed.

`prepare` writes the questions of Greenhouse's form into a file next to the resume. GitLab's form asks for a country, with every country in the world as a choice, so the file shows the first 15 and a count. It cannot do this for Lever, whose documentation says it does not expose a company's own questions. The command says so in the file.

It never applies. The answers are statements about a person, and that person should read them first.

`co jobs` is experimental. If a board does not load, write to aaron@openonion.ai with its address.
