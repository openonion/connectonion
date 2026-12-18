---
description: After co rem upgrade run, co browser failed on every command because the new uv tool environment had neither Onionwright nor pip. The upgrade now carries Onionwright across, and the installer falls back to uv pip.
tags: [co browser, Upgrade]
---

# The browser survives an upgrade

After `co rem upgrade run` installed 1.9.8a2, every `co browser` command failed with `Could not install Onionwright … No module named pip`. There were two causes.

The upgrade builds co a fresh uv tool environment. Onionwright, the browser driver, had been installed into the old environment, and the new one did not have it. Now the upgrade looks at the environment it is about to replace. If that environment has Onionwright, the new one is installed with it.

uv also creates its tool environments without pip, and the installer ran `python -m pip`. Now, when this Python has no pip, the installer uses `uv pip install --python <this interpreter>`, which puts the package where co can import it. When uv is not on PATH either, the message says so and names what to install.

Issue: #3654.

The fix ships in preview 1.9.8a3.
