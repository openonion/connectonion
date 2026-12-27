# Which Mac did I pair?

I opened Devices with the phone offline and saw “Paired Mac”. The fingerprint below it gave me an exact identifier. I still couldn't tell which computer to wake up.

The paired reader can now ask the Host for the computer's name and the names of other devices the owner has verified. An SSH alias alone doesn't put a machine on that list. Knowing its name doesn't tell us it's online, either.

The distinction matters during an outage. If a policy file can't be read, the Host withholds the list so the phone can keep its saved names. A successful read with no other devices returns an empty list.

[Compare the offline screens in a test notebook](../acceptance/rem-owner-devices/README.md).
