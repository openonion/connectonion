# The nod that was a chopping board

*2026-12-26*

You are cooking, your hands are wet, and the agent wants to know whether to send an email. With AirPods in, it can ask in your ear, and you can nod. Apple hands the angle of your head to a Mac app, so reading a nod looked like the easy part: the head goes down and comes up again.

So does the head of a person who looks at the chopping board. If `co nod` takes that as a yes, an email goes out that nobody agreed to.

We wrote down what a person in a kitchen does with their head and turned each one into a test: looking down and up, a glance at the door, chewing, walking, bending down, nodding along to a song. Each of them had to come out as no answer. Then we looked for what separates them from a nod.

The size does not help, because looking at a board is a bigger movement than most nods. The pause does. In a nod the head turns round at the bottom at once. When you look at something, you stay there, if only for half a second. So a stop longer than 0.45 seconds at a turning point ends the movement, and one half of a nod is not an answer.

The song was harder, since a person who moves to music does nod, over and over. What is missing there is the end. After an answer the head is still. `co nod` waits for 0.7 seconds of stillness before it says yes, and more than ten movements in a row count for nothing.

```bash
co nod ask "Send this email to Maya?"
yes
```

A shake needs three movements where a nod needs two, because turning to the door and back is two.

Everything that fits neither is `unclear`, and so is taking the AirPods out. The command exits with 0 for all three words. We thought about giving "no" its own exit code and decided against it, because agents often read a failed exit code as a broken command. The skill that comes with it tells the agent to read the word and never to chain the action behind `&&`.

The Mac side is a small app, because macOS gives head movement only to an app that says why it wants it. We took that sentence out once, on one of GitHub's Macs, to see what happens. With the sentence, macOS asked the person and offered Allow. Without it, the app was gone before the first reading.

The movements in our tests are drawn with a formula, and real necks are less tidy. `co nod test` asks you for a nod and a shake and prints how far your head moved and how quickly. If it misses yours, write to aaron@openonion.ai with those numbers. `co nod` is experimental.
