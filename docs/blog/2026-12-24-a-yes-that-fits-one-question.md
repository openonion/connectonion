# A yes that fits one question

An agent stops and asks: may I send this email? You are in a queue at the bakery, and the question is on a laptop at home. Most tools solve this by putting an Approve button on the phone. The button sends the word "yes" to the computer, and the computer believes it.

That leaves a simple question open. Suppose something else on the network sends the word "yes". Or the phone shows one email, and by the time you tap, the agent has a different one ready. The computer can't tell any of these apart, because "yes" doesn't say what it is a yes to.

So in the new Host code the phone doesn't send a word. It sends a signature. The key was made inside the phone's security chip, and the chip only uses it after your face or your finger. What gets signed is the question's id and a hash of the exact text the phone was sent, along with your answer. The Host still has the text it sent. If the two don't match, or the question has already been answered on the laptop, the signature is worth nothing.

A no is different. It lets nothing happen, so it needs no signature and no face. Saying no should be the easy one.

The second decision was about what a phone is. The quick way was to add it to the admin list, where every door is already open. But an admin can chat, read files and run commands, and a phone gets lost in taxis. A paired phone here can do two things: see your open questions and answer them. `co trust phone` pairs one with a QR code that works once, and `co trust phone remove` cuts it off within a second, even with the app open.

The detail that needed the most care is a dull one. The obvious thing to sign is a small piece of JSON. But two languages both write perfectly good JSON and don't write the same JSON: spaces, slashes and the order of keys all differ, and a signature doesn't forgive that. So the signed text is six plain lines, and the question travels as one string that nobody parses before hashing it.

We ran this against a real Host process with a separate client, written in another language, that shares no code with it. It paired, answered three questions, and tried to answer again after they were settled. Every second try was refused. The same run went through the relay's own code on a local machine. What nobody has done yet is tap a real phone. The notification also needs a server part that doesn't exist yet, so for now a question shows when you open the app.
