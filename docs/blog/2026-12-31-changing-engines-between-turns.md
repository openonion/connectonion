# Changing engines between turns

You choose a different engine for a Bot and immediately ask it to
continue. Which engine gets the question? When the new turn reads the
settings while the change is still being saved, it can pick the old one.

In a test we paused the settings write and tried to start the next turn.
The turn now waits for the write. It can then pick up the conversation
from the messages visible in REM. The draft limits that history to the
last 32 messages and 24,000 characters. Older context can fall outside
the window, but a new engine never needs the previous one's tool traces.
