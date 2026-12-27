# Check a REM conversation after sending

A Host can acknowledge a Bot turn before the provider finishes. The conversation projection now carries a failure flag when that turn failed or was interrupted. A client can keep the message visible while waiting and offer the text again on failure. The raw provider error stays on the Host.

An owner can attach up to five files totaling 3 MB to a turn. The Host places each batch in a private folder under the REM state directory. The native Bot receives the file paths. The reader displays the filenames and keeps the full paths out of the user bubble.

Personal tasks use the same task history as other work. A creation key protects retries and the completion commands only accept personal tasks without a pending question or Bot assignment. An owner can also explicitly submit a short M4A recording to the configured cloud transcription service. The returned text is a draft until the owner sends it.

The signed transport and the local helper exercise the same code. Run the REM work, Bot choices and reader API tests before updating the Host.

A task with a Bot, memory links, time or notes uses the owner-only `compose` action. A Host that only supports simple tasks rejects it before writing anything. The Host records the request key, validates local memory paths and passes the task to the chosen Bot. The time is a planning hint, with no scheduled execution. An unconfirmed handoff stays visible and retrying the same key never queues a second turn. Check the conversation for a reply.

## Keep Codex Bot turns out of Recents

The scheduled notebook pass uses `codex exec --ephemeral`. REM Bot chats still need App Server for interactive approvals and steering. The Host now starts each Codex Bot turn with `ephemeral: true` and ignores legacy provider thread IDs. Archiving after a turn would still expose it while running.

REM keeps the conversation. Each turn gets the current card and memory plus up to 32 previous visible messages, capped at 24,000 characters. Older messages stay in REM. The Host adds the transcript just before inference to avoid copying it into each invocation trace. Internal reminders and tool output are excluded. Normal Codex sessions and existing conversations are unchanged.
