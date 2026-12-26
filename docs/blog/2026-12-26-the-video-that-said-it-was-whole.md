# The video that said it was whole

*2026-12-26*

Bilibili and Xiaohongshu are where many Chinese creators publish, and neither lets an ordinary account post through an official API. So `co bilibili prepare` and `co xiaohongshu prepare` do the work before the upload. They check a video or a set of pictures against the limits the sites publish, put everything in one folder and print the steps. A person uploads it.

A check like this reads the video's own numbers: how long, how large, how wide. We made a 40-second video, cut its file off at 9 of 26 megabytes, and asked FFmpeg's `ffprobe` how long it was. It said 40 seconds, with no error.

An MP4 prepared for the web keeps its table of contents at the front. When a download or a copy breaks off, the table is there and most of the video is not. Our first version found nothing wrong and packed the folder. The person would have learned about it from the site, after the upload.

Now the command also looks for something in the last ten seconds:

```
half.mp4 says it lasts 40 s, but its end is missing. Next: export or copy it again
```

It jumps there, so the length of the video hardly matters. On our short one it took a tenth of a second. The same cut in MKV and FLV files is caught too. A cut TS file has no such table and gives its real, shorter length, which the answer shows.

Subtitles got the same kind of check. When they go on after the video ends, they were made for another cut.

Both commands are experimental. If a site's page shows a limit that we have wrong, write to aaron@openonion.ai with the number.
