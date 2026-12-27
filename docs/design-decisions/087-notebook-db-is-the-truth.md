# 087: notebook.db is the source of truth; Markdown is an export

Status: decided (owner, 2026-12-07). Tracked in #3662. Tasks moved in 1.9.8a7. Policy has a preflight
(#3670); its cutover is not done. Supersedes, for the notebook's own records, DD-081's "Markdown pages
remain authoritative".

## The owner's words

> 我们是不是可以让 Codex 写成 JSON 格式的文件呢？然后再把 JSON 格式的文件通过命令行插入到数据库里面……
> 如果需要导出 Markdown 文件的话，我们是不是可以一键把所有内容全部导出成 Markdown 文件？

## The decision

- **`notebook.db` holds the truth**: Tasks, and then policy and pages. Writes go through
  `co rem put` (schema-validated JSON), or through checkout/checkin for long pages. Every write appends a
  row to `changes`, and `changes` is what devices sync (DD-086).
- **`rem.db` becomes `cache.db`.** It is derived and can be deleted and rebuilt.
- **Markdown is an export** (`co rem export --markdown`), plus revisions and backups.
- **Space was not the reason.** Pages are about 10 MB of the notebook's 1.4 GB. The reasons are:
  - one write path, with validation;
  - an ordered change log to sync;
  - no merge of hand-edited files.

## Rules for the cutover

1. A dry run on a copy comes first, with a byte-level round trip (#3670).
2. **Nothing may be lost.** If a rule exists only in a cache (for example a `never` term absent from the
   policy files), the cutover refuses until it is imported.
3. A rule whose evidence is not an owner decision migrates as *proposed* (DD-085).
4. Policy is stored as structured rows: recipient × channel × level ceiling, plus never-lines. Markdown
   blobs are only the preflight's staging shape.
5. Device-local secrets (invite keys, DD-086) are never written to `notebook.db`.

## Related

#3662, #3670, #3636 (Tasks), DD-081, DD-085, DD-086.
