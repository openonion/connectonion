# The word the second pass couldn't fix

In a machine learning lecture, the speaker switched from Mandarin to English to name the softmax function, then back to Mandarin to describe its output, y prime. Our local recognizer heard “soft mix” and “wifi”.

We gave Codex the transcript. It fixed softmax. It left wifi alone.

That second mistake was the interesting one. A reader could guess the name of the function from the words around it. To recover the variable, a reader might need the slide. We had given the proofreader neither the slide nor the audio. In a separate run on just that sentence, it even gave Wi-Fi its proper spelling.

We were deciding whether every voice note in ConnectOnion should go through that second pass. We tried 18 conversation clips and six lecture clips from [a collection of Mandarin and English recordings](https://huggingface.co/datasets/Maxkuo/Qwen3-ASR-zh-TW-train). With the larger Paraformer model, we counted 51 edits against 472 reference units, counting a Chinese character or an English word as one unit. After batch correction we counted 48. Three clips got closer to the reference and three moved further away. Some differences were as small as the choice of a Chinese grammatical particle.

Then we tried the timing a person dictating a note would experience. On an Intel N100, the median local decode took 0.48 seconds with the model loaded. Launching a fresh Codex CLI process for a single correction took 4.6 to 5.0 seconds across three trials. That was a long wait to get a better spelling of the wrong word.

So someone who chooses local recognition can stop at the first pass. After installing the local runtime and Paraformer weights, run `co asr note.m4a --provider paraformer`. The audio stays on the machine. Add `--correct codex --json` to send the transcript for proofreading and keep both versions. When the difference matters, you can still go back to the recording.
