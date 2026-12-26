# The first press takes no picture

*2026-12-26*

You stand in front of the fridge and ask "what can I cook with this tonight?" The agent on your computer could answer, if it could see the fridge.

Glasses pair with a phone, so we expected to need a phone app of our own, and a phone app is a lot of work to own. For Mentra Live it turned out to be 80 lines. Mentra's phone app runs small apps written by anyone, and loads them from a QR code. `co glasses pair` writes such an app, with the address of your computer and a secret in it.

Mentra's documentation is moving. The page about photos that we read showed an older kit, where the code lived on a server. The new package has the code on the phone and other names for things, so we went by the package itself. It also brings a pretend pair of glasses for testing: we could press the button, say a sentence, show it a picture and read what the glasses would have spoken. Behind it ran the real `co glasses`, with a picture of half a megabyte. The answer came back in half a second.

Then we made the agent slow. The first version held the phone's request open for 40 seconds. We found no page that says how long a phone waits for a silent answer. So the app now asks again every 8 seconds, for about ten minutes. A 20 second answer took three requests.

The pretend glasses also counted pictures, and that number shaped the rest. Talking without a press takes none. The first press takes none either: it says who gets your question and your picture, and which model that is. Only the next press asks. Once the answer is given, the picture is gone from the phone and from the computer.

`co glasses` is experimental. If it misses a question, write to aaron@openonion.ai with what you pressed and what you heard.
