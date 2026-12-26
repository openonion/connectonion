# An upgrade keeps what you installed

A NAS that had worked for months stopped answering one morning. Every `co syno` command said the OS credential store was unavailable. The password was still in the macOS Keychain. Nothing about the NAS had changed.

What had changed was co itself. The scheduled upgrade had run overnight, and `uv tool install --force` builds the new environment from the install spec and nothing else. The spec said `connectonion==<version>`. It did not say `[synology]`, so keyring, which only that extra brings, was simply not there afterwards (#3576).

We had already met this once. The browser driver vanished the same way after every upgrade, and #3654 fixed it by carrying onionwright across. That fix named one package. The real rule is wider: whatever extra you chose should survive the upgrade you did not choose.

So the upgrade now looks at the environment it is about to replace. If keyring, pysnmp or paramiko is there, the new spec names `synology`. neonize means `whatsapp`, and openpyxl means `rem`. The install becomes `connectonion[synology,whatsapp]==<version>`, and the extras keep their own pins instead of whatever version happened to be lying around.

The check reads `*.dist-info` folders on macOS, Linux and Windows layouts alike. It adds nothing for an extra nobody installed.
