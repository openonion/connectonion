# The empty sandbox list

The first command in a video render worked. `co sandbox list` returned
`[]`. The service reported that it was ready. Then creating a sandbox
failed with “Preview or network access denied.” The page was a local
canvas animation. Why would it need network access?

The same request failed with the default image and the Node image.
Changing the image couldn't help. The server checks who can create a
sandbox before it looks up the image. Someone who loses preview access
still needs to find and delete any sandboxes they own. That's why the
list keeps working.

The server now reports the current tier. T0 users can reach T1 through
$100 in cumulative Stripe top-ups or an administrator grant. A separate denial tells someone who requested
network access when they can leave out `--allow-network`.

Getting past that check would have exposed another problem. The video
image had FFmpeg, but the first frame was still inside a web page.
We put Chromium and Puppeteer in the image so the job can stay offline.

That choice costs a snapshot rebuild. It also gives us a check we can
run before accepting a job. The server asks the browser at the path the
capture script uses for its version and asks Node to load `puppeteer-core`.
Neither check opens a page. The local example produced 60 H.264 frames
from two seconds of canvas at 30 fps. The test that still matters for
approval is launching Chromium with its sandbox enabled inside Daytona.
