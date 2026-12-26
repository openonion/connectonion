# co gsheet

Read and write a Google Sheet row by row, keyed by its header row, so an agent
can add one row or change one status without downloading the whole file and
uploading a copy over people who are editing it. It uses the same Google
sign-in as `co gdrive`; with only read access to Drive, it can read but not
write.

## Commands

```bash
co gsheet list                                           # Sheets you can open
co gsheet read "Video tracker" --tab Videos              # JSON rows keyed by the header row
co gsheet read <sheet-id> --where status=filming         # only rows where a column equals a value
co gsheet append <sheet-id> --tab Videos --row '{"topic":"Teaser","status":"to film"}'
co gsheet update <sheet-id> --tab Videos --row 7 --set status=published --set views_7d=1200
```

- A sheet is a URL, an id, or an exact title. A title that matches more than
  one Sheet is refused, with their ids.
- `read` prints one JSON object per row, with `_row`, the row number to give
  `update`. Empty rows are left out. `--range A1:F50` reads plain rows instead,
  so it does not go together with `--where`. A `--where` column that is not in
  the Sheet is refused with the list of columns.
- Two columns with the same name are read as `status` and `status (2)`, and
  `append` and `update` take those names too.
- `append` and `update` take column names from row 1. An unknown column is
  refused and nothing is written. `update` changes only the cells named with
  `--set`, and row 1 cannot be changed with it.
- Values are entered as if typed into the Sheet, so `=SUM(B2:B9)` stays a
  formula and `1200` becomes a number. `null` in `--row` is an empty cell.
