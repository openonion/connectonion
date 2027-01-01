# co zotero

Search the research library on your computer, and cite a paper the way Zotero itself does.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co zotero search "retrieval augmented generation"   # titles, creators and years
co zotero search "cephalopod" --everywhere          # also abstracts, DOIs, notes and the text of saved PDFs
co zotero show AYHG4PMQ                             # all fields, abstract, notes, and where the files are
co zotero cite AYHG4PMQ --style apa                 # for the text, and for the reference list
co zotero add-note AYHG4PMQ "Uses the same dataset as Lee 2024" --yes
```

`AYHG4PMQ` is a paper's key. `search` prints it.

## Setup

1. Open Zotero on this computer. It has to stay open.
2. In Zotero's Settings, Advanced, turn on "Allow other applications on this computer to communicate with Zotero".

No account and no key. Reading works offline. `add-note` needs Zotero 10 or later.

## What each command prints

- `search`: how many papers match, and for each its key, type, title, creators, year, and number of notes and files. With no match it says so, which is the moment for an agent to stop, and not to make up a reference.
- `show`: Zotero's fields, the notes as plain text, and the path of each file, so the agent can open the PDF. A file that Zotero has not downloaded to this computer has `"path": null`.
- `cite`: `in_text`, `reference` as plain text, and `reference_html` with the italics. Zotero writes all three. `missing` names a title, creator or date that the paper's record lacks.
- `add-note`: a preview. With `--yes`, Zotero opens a window and asks the person at the computer. **Allow** is for this one note, **Always Allow** for later ones too, **Deny** saves nothing. The command waits two minutes for the answer.

`co` keeps the permission from Always Allow in its own settings folder. To take it back, clear the authorizations in Zotero's Settings, Advanced.

## Numbered styles

IEEE, Nature and others number the papers in the order the text cites them. `cite` asks about one paper at a time, so Zotero answers 1 for each. The output says so under `numbering`. Put the paper's own number in both places.

Author and year styles have a smaller version of this. Two papers by the same people in the same year become 2020a and 2020b only when they are listed together, so add the letter yourself.

## Limits

- My Library only, without group libraries.
- A style that Zotero does not have yet is downloaded by Zotero, which needs the internet.
- No adding, editing or deleting of papers. A note is deleted in Zotero.
- Highlights inside a PDF are found by `--everywhere` but not printed by `show`.

Sources: [Zotero local API](https://www.zotero.org/support/dev/web_api/v3/local_api), [style names](https://www.zotero.org/styles). Issue: [#4218](https://github.com/openonion/connectonion/issues/4218).
