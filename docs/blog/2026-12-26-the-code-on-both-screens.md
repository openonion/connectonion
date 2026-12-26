# The code on both screens

Scanning the QR code gets the phone to the point where it can ask to pair. The person at the terminal still has a decision to make. Does the number on this phone match the one on the computer?

`co sms pair` groups the six digits in threes. Compare both groups before pressing Enter. Type `n` to cancel if either group differs or you cannot check the phone.

The CLI tests supply a simulated phone and check the call that confirms pairing. Enter makes one call. Cancelling makes none. Those tests leave the camera and QR scan for a device check.
