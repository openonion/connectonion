# The answer that never reached the Bot

The manager asked which day to put on a report. I picked Tuesday. Then the conversation stopped.

The answer was still on this side of the provider. Codex had timed out locating its workspace before opening a thread. Our overnight jobs already wait briefly when that happens. A daytime Bot starts a temporary session, so it missed the same recovery.

The useful boundary is the first turn. While the provider is locating a workspace we can wait within the existing deadline. After a turn starts, repeating it could do the work twice.

In a fresh notebook the manager asked its question, took Tuesday and returned the report. Both turns still took over thirty seconds. Recovery and response time deserve separate tests.
