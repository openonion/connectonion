# co bilibili, co xiaohongshu

Get a video or a note ready for Bilibili (B站) or Xiaohongshu (小红书). A person uploads and publishes it.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co bilibili prepare ./talk.mp4 --title "用 Python 写一个智能体" --tags Python,AI --cover ./cover.png --text ./about.md --subtitles ./talk.srt
co xiaohongshu prepare ./photos --title "周末去哪儿" --text ./note.md --tags 悉尼,徒步
```

`co` never signs in, opens the page or clicks for the person:

- **Bilibili** has an official upload API, for companies only. Its [sign-up rules](https://open.bilibili.com/doc/4/cbdcee3b-f57e-5c7b-cf27-83892fb811c4) say that individual developers cannot apply yet.
- **Xiaohongshu** has no public API for posting that we could find. Its [agreement](https://agree.xiaohongshu.com/h5/terms/ZXXY20220331001/-1) forbids third-party software it has not approved, and in March 2026 it [said](https://finance.sina.com.cn/wm/2026-03-10/doc-inhqpaek6235646.shtml) that it bans accounts run entirely by AI.

## Setup

No account. For a video, `ffprobe` must be installed. It comes with [FFmpeg](https://ffmpeg.org/download.html).

## What you get

A new folder next to the video or the pictures, such as `talk-bilibili/`, and the steps for the person with the address of the upload page.

| File | |
|---|---|
| `video.mp4`, or `picture-01.jpg` and so on | pictures are numbered in the order a person counts: `IMG_2` before `IMG_10` |
| `cover.png`, `subtitles.srt` | Bilibili, if you gave them |
| `title.txt`, `text.txt`, `tags.txt` | to copy; one tag or topic on each line |

The video and the pictures are the same files under a second name where the disk allows it, so a video of 3 GB takes no more room. Change the original, and the one in the folder changes too. A folder that exists is never overwritten.

In a `.md` text the Markdown signs are taken out. Both sites show plain text, and a `# heading` would look like a topic.

## What is checked

When a limit is broken, each one is named and nothing is written.

| Bilibili | Limit it publishes |
|---|---|
| Video | up to 4 GB, under 5 hours, 4096x4096, 120 fps, 60 Mbps; `co` measures the average bitrate |
| Kind | mp4, flv, avi, wmv, mov, webm, mpeg4, ts, mpg, rm, rmvb, mkv, m4v |
| Cover | jpg or png, up to 5 MB, at least 960x600, best 1146x717 or more |
| Title, text | under 80 and under 250 characters |
| Tags | at least one; together under 200 characters |

| Xiaohongshu | Limit it publishes |
|---|---|
| Title, text | up to 20 and up to 1000 characters |
| Pictures | 1 to 18 |
| Video | one; we found no published size or length |

Two checks are our own. A video whose end is missing is refused: a broken download still says its full length. So are subtitles that go on after the video ends, because they belong to another cut.

**The site's page has the last word.** Bilibili's numbers are from the documents of its upload API, and its page may take more: its customer service says that one video may last 10 hours. Xiaohongshu's are from its documents for mini tools that open a note in the app. When the page shows a larger number, add `--anyway`: the folder is written, and `over_the_limit` lists what was too much.

Two fixes with FFmpeg, for a cover and for a video that is too large:

```bash
ffmpeg -i photo.webp -vf "scale=1920:1200:force_original_aspect_ratio=increase,crop=1920:1200" cover.jpg
ffmpeg -i talk.mov -vf "scale=1920:-2" -c:v libx264 -crf 20 -c:a aac talk.mp4
```

## If AI made any of it

Since September 1, 2025, Chinese rules require a label on AI-made content. On Bilibili it is `该视频使用人工智能合成技术` under `创作声明`. The steps remind the person each time.

Sources: [Bilibili, video limits](https://open.bilibili.com/doc/4/1c4302da-8171-d036-5400-ca0dec077045), [cover](https://open.bilibili.com/doc/4/8243399e-50e3-4058-7f01-1ebe4c632cf8), [title, text and tags](https://open.bilibili.com/doc/4/f7fc57dd-55a1-5cb1-cba4-61fb2994bf0f), [kinds of file and 10 hours](https://www.bilibili.com/opus/1146916045161758768), [Xiaohongshu, note limits, 3.3](https://miniapp-sandbox.xiaohongshu.com/minitool/doc), [Bilibili's AI label](https://m.thepaper.cn/newsDetail_forward_31523045), [labelling rules](https://www.cac.gov.cn/2025-03/14/c_1743654684782215.htm). Issue [#4233](https://github.com/openonion/connectonion/issues/4233).
