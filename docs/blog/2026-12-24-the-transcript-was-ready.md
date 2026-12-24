# The transcript was ready

The task row still said “Transcribing” even though the words were ready. I passed a synthetic transcript to the Host and waited 21 seconds while the editor made a title and a list. Closing the app in that gap could cost another audio upload.

[The split request](https://github.com/openonion/connectonion/issues/4171) gives the phone the words first. It saves them in the existing private draft, discards the audio and asks for the outline. The editor gets a ticket scoped to that transcript. A second request can wait for the same edit.

In a restart test the first editing request lost its connection. The replacement reader asked for the outline again. We counted two editing requests and one upload. The editor still takes time, but the phone now knows what it is waiting for.
