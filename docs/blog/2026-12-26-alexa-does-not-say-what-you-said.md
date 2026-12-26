# Alexa does not say what you said

*2026-12-26*

There is a microphone in many kitchens already. We wanted "Alexa, ask home helper when the plumber comes" to reach your own agent, and the answer to come back out of the same speaker. Amazon lets you build a private skill for that, on your own speakers, without publishing it.

The first surprise was in Amazon's guide. A skill never gets the sentence. It gets the name of a pattern that matched, and the words in the gap. With a pattern like "when {something}", our agent would have read "the plumber comes", which is no question at all. So `co alexa setup` writes one pattern for each first word, and names each pattern after its word. "When" comes back from the name. 小度, Baidu's speaker, sends the whole sentence as text.

The second one was about the lock on the door. Your address is public, so every request has to prove that Amazon signed it. We made up our own certificates and ten requests, one of them good. Amazon's own JavaScript kit and `co` then judged the same ten, and disagreed on one: an address that begins in Amazon's certificate folder and climbs out of it with `/../`. The kit accepts it. Amazon's guide says to tidy the address before looking at it, and `co` does.

Then there is time. Alexa waits about eight seconds, and agents are often slower. After 6.5 seconds `co` says "I'm on it. Open me again in a minute to hear the answer", and keeps the answer for the next person who opens the skill. That person may be a guest. A speaker cannot tell, so every question arrives as "someone at home".

`co alexa` and `co xiaodu` are experimental. If a question gets lost, write to aaron@openonion.ai with what you said and what came back.
