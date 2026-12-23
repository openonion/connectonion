# arXiv CLI (`co arxiv`)

Search arXiv, read a paper's metadata and abstract, and download its PDF. There
is no login and no key.

```bash
co arxiv search "tool use agents" --category cs.AI -n 5
co arxiv get 2401.01234
co arxiv pdf 2401.01234 --out paper.pdf
```

`search` and `get` print JSON on stdout. The `Next:` line goes to stderr, so a
pipe receives only the data:

```bash
co arxiv search "retrieval augmented generation" --sort submitted | jq -r '.papers[].title'
```

## `co arxiv search QUERY`

Every word has to match somewhere in the paper. Put a phrase in double quotes
to match it exactly. arXiv's own syntax also works: `ti:` for the title, `au:`
for an author, `abs:` for the abstract, joined with `AND`, `OR` or `ANDNOT`.

| Option | What it does |
|---|---|
| `--category cs.AI` | Only papers listed in that category |
| `-n`, `--limit` | Papers per page, 1 to 100 (default 10) |
| `--start` | Papers to skip, for the next page |
| `--sort` | `relevance` (default), or `submitted` for the newest first |

The answer is `{"total", "start", "papers"}`. Each paper has `id`, `title`,
`authors`, `abstract`, `published`, `updated`, `primary_category`,
`categories`, `comment`, `journal_ref`, `doi`, `url` and `pdf`.

## `co arxiv get ARXIV_ID`

Takes a new id (`2401.01234`), an old one (`cs/9901001`), either with a version
(`2401.01234v2`), or an `arxiv.org` link. Without a version you get the latest.

## `co arxiv pdf ARXIV_ID`

Saves the PDF as `2401.01234.pdf` in the current folder, or at `--out`. An
existing file is never replaced unless you add `--force`.

## Limits

- arXiv asks API users to wait three seconds between requests. Each command
  sends one request, so space out your own loops.
- The commands return data and do not summarise papers.
- A few papers have no PDF. `co arxiv pdf` says so and writes nothing.
