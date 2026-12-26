"""The password vault agents may ask, and never see (`co vault`).

Three small parts: `entries` lists what is saved on the REM Keys pages (names and sites, never a value),
`site` decides whether a page is the one an entry belongs to, and `ask` puts the question to the owner.
The values stay in the macOS Keychain (`rem/vault.py`); the browser daemon fills them in.
"""
