# The reply that already arrived

Ask one Bot to get a button label from another. The specialist suggests “Record task.” The first Bot comes back with “No reply arrived.”

We found this mismatch by following a voice task from a phone into both conversations. The same consultation ID appeared on the request and the answer. Sending the question again would have made the specialist do the work twice.

For a text follow-up, the Host now checks a few common English and Chinese phrases that report a missing reply. If the current call has a confirmed answer and the summary omits it, the Host returns the answer. An ordinary recommendation still stands, even when it paraphrases the specialist.

The [regression tests](../../tests/unit/test_rem_bots.py) also cover uncertain delivery. In that case the Host leaves the message alone. Picking the most recent answer from the other conversation could give you a label meant for a different button.
