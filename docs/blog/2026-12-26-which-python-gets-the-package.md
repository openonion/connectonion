# Which Python gets the package?

The first command in the pip instructions failed before it could install ConnectOnion. The Mac in [#2446](https://github.com/openonion/connectonion/issues/2446) had a `python3` command. Its shell could not find `pip`.

Running `python3 -m pip install connectonion` asks that interpreter to run its own copy of pip. That also answers a second question on a machine with several Pythons. The package goes to the environment selected by `python3`.

There is a limit to this fix. If `python3 -m pip --version` reports a missing module, the interpreter itself lacks pip. Changing the spelling again will not help.
