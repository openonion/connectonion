# co deepl

Translate a whole file and keep its layout: Word, PowerPoint, Excel, PDF, web pages, subtitles and more. Short texts work too.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co deepl file offer.docx --to zh                          # preview: what is sent, where it lands, what it costs
co deepl file offer.docx --to zh --yes                    # saves offer-zh.docx
co deepl file talk.srt --to en-us --output talk-en.srt --yes
co deepl text "Bis morgen" --to en-gb                     # - instead of the text reads stdin
co deepl usage                                            # characters used, and the limit
co deepl languages                                        # codes for --to and --from
co deepl glossaries                                       # your own word lists
```

## Setup

Make an API key in your [DeepL account](https://www.deepl.com/your-account/keys) and save it:

```bash
co env set DEEPL_API_KEY <key> --secret
```

## When it is worth it

For a sentence, an agent's own model is enough. DeepL is worth it for a file that must keep its tables and layout, and for a team's own word list. Make the list at deepl.com, then add `--glossary <id>`. For a file, DeepL then needs `--from` as well.

A translation can be wrong. For contracts, medicine and law, have a person read it.

## What it costs

DeepL counts a Word, PowerPoint, PDF or picture file as at least 50,000 characters, even when it holds one line. Text files such as `txt`, `md`, `html` and `json` count as what they hold. DeepL's trial plan has 1,000,000 characters in all, so it is good for 20 short Word files. That is why `file` prints a preview until you add `--yes`.

DeepL charges when the translated file is downloaded. If it needs longer than `--wait` (600 seconds), nothing is downloaded or charged, and the same command with a longer `--wait` starts again.

`text` runs at once and uses the characters of the text.

## What DeepL may do with your text

Text and files go to DeepL. On the paid plans DeepL deletes them after the translation. On the free Developer plan its terms let DeepL store them for ever, and forbid personal data. Use a paid plan for anything private.

## Limits

- A file that is already there is never replaced, and the check comes before anything is sent.
- Most kinds of file may have 10 MB on the free plan, text files 1 MB, subtitles 150 KB. [All sizes](https://developers.deepl.com/docs/resources/usage-limits).
- An old `.doc` file comes back as `.docx`: name it with `--output offer-zh.docx`.
- Not included: live captions for calls. They need a DeepL account with voice access.

Sources: [files](https://developers.deepl.com/docs/best-practices/document-translations), [limits](https://developers.deepl.com/docs/resources/usage-limits), [plans](https://support.deepl.com/hc/en-us/articles/360021200939-DeepL-API-plans), [terms](https://www.deepl.com/en/pro-license). Issue: [#4398](https://github.com/openonion/connectonion/issues/4398).
