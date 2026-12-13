# Run a REM Bot on another computer

Use this when your laptop holds your notebook and your other computer has the native tools you need.

1. Run a REM Host on both computers with distinct identities. Pair them and confirm ownership on both. The computer holding your notebook must already be a Host admin on the other computer. Pairing alone grants no execution rights.
2. On the receiving computer, open the same Bot's settings. Choose **This computer** and the harness, provider and model you want that Host to make available. The Bot must be active.
3. In the notebook's live reader, open **Bots**, choose the Bot and open its settings. Select the paired device, match its runtime settings and save. A failed check keeps the previous selection.
4. Ask a question or hand the Bot a Task. Read the answer in the original chat. Choose **This computer** to move subsequent turns back.

Each turn uses signed commands on a sealed connection. The origin checks the destination before sharing the prompt, Bot instructions and memory. The destination checks the caller's admin status, device ownership and runtime again. Only the origin edits the Bot conversation. The destination retains native resume state per caller, Bot and runtime. The native provider may retain its own history.

## Limits

The remote runtime works in its own workspace. Files, local notebook commands and interactive approval prompts do not travel with the turn. Ask the Bot to return its work in chat. Restricted Hosts cannot delegate. A remote turn never starts a local worker as a fallback. A disconnected call can leave work running on the remote computer. Check there before retrying. Revoking a device prevents new turns.
