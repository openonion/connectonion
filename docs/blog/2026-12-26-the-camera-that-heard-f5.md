# The camera that heard f/5

*2026-12-26*

Someone filming alone walks back to the camera for every change. `co camera` lets an agent do that walk: set the ISO, take a test photo, start and stop the video, copy the clips.

The hard part already exists. gPhoto's free program, `gphoto2`, has talked to cameras over USB since 2000. Its source even contains a pretend Nikon D750 for testing, so we built that and gave it orders.

We asked for aperture 5. It set f/5.6 and reported success. `gphoto2` looks for a choice spelled exactly `5`, finds only `f/5`, and then takes the 5 as a position in the list. Counting starts at zero, and number 5 is f/5.6. A photographer would notice. An agent reads "exit code 0" and moves on. So `co camera set` checks the camera's own list first, and sends only a value that is on it.

Then we started a video on a camera that refuses. `gphoto2` printed the refusal, waited for the full length of the video, and exited with 0 again. An agent would have reported a recording that never began. Now any complaint counts as a failure, and `record start` answers only after the camera has taken the order.

The third surprise was in the driver's source. When `gphoto2` exits, it switches a Nikon's live view off, and the same driver switches it on before any video. We taught the pretend camera to film, and its log showed live view going off with the video still running. So `gphoto2` stays in the background until `co camera record stop`, or until a time limit.

One last default: after copying a new photo, `gphoto2` deletes it from the camera. `co camera` always asks it to keep the photo. Many cameras hold such a photo in their memory only, so for a copy on the card, run `co camera set capturetarget "Memory card"` once.

`co camera` is experimental. If your camera does something else, write to aaron@openonion.ai with its model and the command.
