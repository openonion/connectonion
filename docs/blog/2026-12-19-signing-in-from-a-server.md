# Signing in from a server you reach over SSH

The overnight mailbox reader from the last post does not run on anyone's laptop. It runs on a small cloud server, and the person setting it up reaches that server over SSH. `co auth microsoft --read-only` could not be finished there.

The reason is how the sign-in hands the credentials back. co starts a one-time listener on `127.0.0.1` on the machine running co, and the OpenOnion server, after Microsoft approves, sends the browser to that address with the credentials sealed to a key only this co run holds. On a laptop the browser and co are on the same machine, so this just works. Over SSH the browser is on the laptop and co is on the server: the browser goes to `127.0.0.1` on the laptop, where nothing is listening, and the page fails to load. The only way around it was to register your own Microsoft app and use the device-code flow, which is exactly the setup work the reader was meant to avoid.

The page that fails to load still has everything co needs in its address: the one-time `state` and the sealed credentials. So when co runs in an SSH session or on a machine without a display, it now prints the sign-in address instead of trying to open a browser, and asks the person to paste back the address their browser stopped on. It checks that the pasted `state` is the one this run issued, opens the sealed box with its own key, and runs the same read-only scope check as a local sign-in. A pasted address from another sign-in is refused and nothing is saved.

Pasting the address does not expose the credentials. They are sealed to a key that exists only in this co process, so anyone else holding the address cannot open them.

A sign-in on a machine with a browser is unchanged. There is no new flag: co decides from the session itself, and only when it is interactive, because an unattended job has nobody to paste anything.

What we did not check: a real SSH session against a real Microsoft tenant. The tests feed a pasted address into the sign-in and confirm that a mismatched `state` is refused before any decryption.
