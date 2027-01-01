# The word that used to be optional

*2026-12-26*

`co beehiiv draft` takes a Markdown file and leaves it in beehiiv as a newsletter draft. beehiiv needs two things for that: a title and the content. There is a third field, `status`, and it is optional.

beehiiv's help page tells its history. Until August 6, 2026, a request without `status` published the post at once, to all free subscribers. Since that day, the same request makes a draft. Code that looked right in July and code that looks right today differ by a mailing to every free subscriber.

So the command always writes `"status": "draft"` in the request, even though beehiiv would now assume it. The other value, the one that publishes, never goes into a request to create a post, and a test checks what is sent. Publishing stays a button in beehiiv.

The second detail is in the answer. beehiiv replies with an ID and a preview link before the post exists, and builds it afterwards. That can fail. An agent that reports "your draft is ready" after the first reply may be pointing at nothing. The command now asks for the post until beehiiv has it:

```bash
co beehiiv draft "What shipped in December" --input-file post.md --yes
```

In our trial, against a stand-in written from beehiiv's reference, a post that took two more questions to appear cost 2.8 seconds in all. One that never appeared ended with "beehiiv took the post and then could not build it, so there is no draft."

Pictures were the last check. A release note often has `![](shot.png)` in it, a file on the writer's own computer. Readers would get an empty box, so the command names the picture and stops.

`co beehiiv` is experimental. If a draft looks different from your file, write to aaron@openonion.ai with the piece of Markdown that changed.
