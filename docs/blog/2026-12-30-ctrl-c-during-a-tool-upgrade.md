# Ctrl+C in the middle of a co upgrade

A failed installer gave me the old command back. Pressing Ctrl+C at the same point left an empty bin directory.

I used a temporary installation for [#3363](https://github.com/openonion/connectonion/issues/3363). The fake installer passed the staging checks, removed the launcher and the old package file, then raised KeyboardInterrupt. The test caught the interrupt and tried to read the launcher. It got FileNotFoundError. The upgrade state had no failure record either.

The backup was already there. Python puts KeyboardInterrupt outside Exception, so the rollback handler never ran. The handler now restores the package and launcher before the interrupt reaches the caller. The upgrade state records which version was running and which version the user tried to install.

This requires Python to run the handler. Pulling the plug during the swap or killing the process with SIGKILL still needs a separate recovery path.
