# Choose a speech recognition provider

The default is still `codex`. To keep audio on this machine, install the local
runtime and one model, then choose that provider. Run these commands on the
machine doing the recognition, including the Host when it calls `asr()`.

## Local CPU recognition

Install FFmpeg (including ffprobe). From this checkout, install the optional
runtime in the same environment that runs `co`. A cloud-only install needs no
native inference packages.

```bash
python -m pip install '.[asr]'
co asr models
co asr install paraformer
co asr recording.m4a --provider paraformer --json
co env set ASR_PROVIDER paraformer
```

`co asr install` without a name installs Paraformer. Installation does not change
the default. `--provider local` is an alias for `paraformer`. To try another
model, use its name for both `install` and `--provider`. For a single invocation,
`--provider` overrides the saved setting. Choose the model by language. The
`--language` hint only applies to cloud providers.

| Provider | Language | Download | Installed model files |
|---|---|---:|---:|
| `paraformer` | Mandarin with English | 234 MB | 232 MiB |
| `paraformer-small` | Mandarin with English, lower memory | 78 MB | 78 MiB |
| `moonshine` | Mandarin Base | 100 MB | 135 MiB |
| `moonshine-tiny-en` | English Tiny | 30 MB | 42 MiB |
| `zipformer` | Mandarin and English | 511 MB | 189 MiB |

The installer downloads a pinned [sherpa-onnx archive](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models)
from GitHub, verifies SHA-256 and keeps only selected files under
`~/.co/models/asr/` or `AGENT_CONFIG_PATH/models/asr/`. Allow space for the
archive and extracted files during installation. Review each model's terms
before use or redistribution. In particular, [Moonshine's license](https://github.com/moonshine-ai/moonshine/blob/main/LICENSE)
distinguishes English weights from the Community License for Mandarin.
Check [the Small model's source](https://www.modelscope.cn/models/crazyant/speech_paraformer_asr_nat-zh-cn-16k-common-vocab8358-onnx/summary)
separately from [standard Paraformer](https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-2023-09-14).

Local recognition never downloads missing weights or falls back to cloud.
It converts audio to mono 16 kHz PCM and splits long windows near quieter
frames every 10–15 seconds. A split can interrupt a word. The last model is
cached within the Python process. Separate CLI invocations reload the model.

## Optional text correction

```bash
co asr recording.m4a --provider paraformer-small --correct codex --json
```

This sends transcript text to a separate Codex CLI session and may consume
account quota. It requires a recent logged-in Codex CLI. Correction is off
unless requested on this call, including on resume. JSON keeps `raw_text`
beside `text`. If correction fails or exceeds the 16,000-character limit,
`text` remains raw and `correction_error` explains why. Silent clips skip
correction. Check technical terms and numbers before acting on the result.

```python
from connectonion import asr

result = asr("recording.m4a", provider="paraformer", correct="codex")
print(result["text"])
```

## Cloud providers

```bash
co asr recording.m4a --language zh
co asr recording.m4a --json
co env set ASR_PROVIDER connectonion
co asr recording.m4a
co asr recording.m4a --provider codex
co asr recording.m4a --resume JOB_ID
```

Replace `recording.m4a` with your existing audio file. The default provider is
`codex`; `ASR_PROVIDER` in co's existing selected env file changes it, and
`--provider` overrides it once. No separate config file or server is needed.
`co --env-file /path/to/settings.env asr recording.m4a` selects a specific co
configuration through the existing CLI. Python callers configure their process
environment or pass the provider explicitly.

```python
from connectonion import asr

result = asr("recording.m4a", provider="codex", language="zh")
print(result["text"])
```

Both cloud providers upload audio. Codex uses your existing file-backed ChatGPT login
under `$CODEX_HOME/auth.json` or `~/.codex/auth.json`. It does not refresh or
modify that file, ask you to paste a token, or send the token to OpenOnion.
Keychain-only Codex credentials and API-key-only login are not supported by this
adapter. If file-backed login is missing or expired, run `codex login` and check
your Codex credential-store configuration. Installing Codex alone does not imply
that ASR access or unlimited subscription usage is available.

ConnectOnion uses the existing `transcribe()` API, co authentication and credits.
`ASR_MODEL` may select a `co/` model, otherwise the SDK default applies. This
setting applies only to the ConnectOnion provider. Existing `transcribe()` calls
retain their original behavior.

No provider fallback or automatic retry occurs. The original file is preserved.
Text goes to stdout and destination/progress to stderr. Short direct requests
return `{ok, provider, text}` with `--json`; long recordings also return a
`job_id` and raw `segments` with source-window start/end offsets. Those offsets
are not word-level timestamps. Errors omit upstream response bodies.

## Long meetings and interrupted work

There is no 50 MiB input-file limit. Install FFmpeg (`ffprobe` and `ffmpeg`) for
local inspection and conversion. For example on macOS, `brew install ffmpeg`.
WAV, MP3, M4A/MP4, FLAC, Ogg and WebM can go directly to cloud providers when short;
other decodable formats are converted locally. There is no upload just to
discover duration.

Long audio is processed one eight-minute window at a time with two seconds of
boundary overlap, converted to 16kHz mono PCM. A three-hour meeting becomes
23 requests rather than a rejected whole file. Only the prepared individual
request has an internal size budget; the original can be larger. The upstream
project's eleven-minute recommendation is not an official Codex limit. This
window size is a conservative implementation choice, not a service guarantee.

Completed raw transcripts are atomically checkpointed in private, owner-only
directories at `~/.co/asr/jobs/JOB_ID/state.json` (or under `AGENT_CONFIG_PATH`).
These local transcript files are plaintext; original audio is not copied into
the checkpoint. Temporary converted windows are removed after each part. Delete
the job directory when you no longer need its saved transcripts/recovery.

On interruption, `--json` reports `job_id`, `completed_segments` and
`partial_text`. Resume with the same original audio and the returned ID:

```bash
co asr recording.m4a --resume JOB_ID --json
```

Resume verifies the original's streamed SHA-256, keeps the recorded provider,
model and language even if default configuration changed, and skips already
checkpointed parts. A second process cannot run the same job simultaneously.
An uncertain request or a failed checkpoint write may require submitting that
one part again; remote exactly-once billing is not promised. No other provider
is invoked to conceal a failure.

The returned text concatenates raw parts in order and preserves repeated words;
two-second boundary overlap may repeat speech. Text similarity alone cannot
prove that a repetition is accidental, so this layer never silently deletes it.
Raw part transcripts remain separate; any later AI cleanup is another version,
not an overwrite. Empty text
can represent silence. No speaker labels, word timestamps or automatic REM
ingestion. Network timeout is 15 seconds to connect and 300 seconds of network
inactivity per request. Keep originals to check omissions or recognition errors.

## Protocol source and experimental status

The Codex provider is an independent Python implementation informed by
[Wangnov/codex-asr](https://github.com/Wangnov/codex-asr), an MIT-licensed Rust
project. It uses `https://chatgpt.com/backend-api/transcribe` with multipart
audio, bearer authentication, an optional account routing header and a JSON text
response. This is the unofficial Codex Desktop dictation endpoint, not the
public OpenAI transcription API or Codex app-server realtime. Availability and
subscription entitlement are not guaranteed and may change.

No external `codex-asr` binary, Rust runtime, token broker or REST wrapper is
installed. Protocol compatibility tests use synthetic credentials and HTTP;
those tests do not establish live account access or recognition quality.
