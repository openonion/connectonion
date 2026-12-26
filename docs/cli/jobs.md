# co jobs

Follow the companies you would like to work for, see which openings are new, and prepare an application.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co jobs add https://boards.greenhouse.io/example           # follow a company
co jobs ls --match "machine learning" --location Sydney    # what is open now
co jobs new                                                # only what was not shown before
co jobs show greenhouse/example/44735                      # one job's text and pay
co jobs prepare greenhouse/example/44735 --resume resume.pdf
co jobs rm greenhouse/example                              # stop following
```

No sign-in is needed.

## Which companies

Companies whose job board is on Greenhouse or Lever. Open one of the company's jobs and look at the address: `boards.greenhouse.io/NAME`, `job-boards.greenhouse.io/NAME`, `jobs.lever.co/NAME` or `jobs.eu.lever.co/NAME`. Give `add` that address. Neither service searches across all companies, so `co jobs` looks only at the ones you follow.

## What each command prints

- `ls` prints JSON, newest first: each job's id, title, location, address and `posted`, the day it was published. `posted` is null when the company does not say. A company that could not be read is named under `not_read`, and the others are still listed.
- `--match` needs every word in the title. `--location` is compared with the company's own words, so `Sydney` does not find "Remote, Australia". When nothing fits, the answer lists the places the jobs do name.
- `new` shows each opening once. `add` counts the openings of that day as seen. With `--match` or `--location`, the openings that do not fit stay new.
- `show` prints the text, the pay if the company gives it, and the page where a person applies.
- `prepare` saves `application-<company>-<number>.md` next to the resume. The file has the form's questions, which of them are required, the choices, and room for the answers and a letter. An existing file is never overwritten.

## What it does not do

- **It never applies.** Both services take applications only with the company's own key. The answers are statements about a person, who should read them first and send them on the company's page.
- **Lever's questions are not in the draft.** Lever does not tell programs what a company's form asks. Greenhouse does.
- Questions about the person's identity, such as gender or veteran status, are left for them to answer on the page.

The followed companies and the openings already shown are in `jobs.json` in `co`'s global folder, `~/.co`.

Sources: [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html), [Lever Postings API](https://github.com/lever/postings-api). Planned in [#4291](https://github.com/openonion/connectonion/issues/4291).
