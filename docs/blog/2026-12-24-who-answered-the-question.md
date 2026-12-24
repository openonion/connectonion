# Who answered the question?

The code Bot is waiting for me to approve a patch. I ask my manager Bot to check with it first. What happens if the manager sends “Looks good” through the same chat box I use?

In REM, typing in that box can answer the outstanding question. The two words carry my authority because of how they arrived. Adding the manager's name to the text would leave that authority intact.

In the test for [#4129](https://github.com/openonion/connectonion/issues/4129), the code Bot has a question open before the manager contacts it. We check that the manager gets the review back and that the original question is still there, down to its revision. The test uses a stand-in for the model so we can inspect exactly what the Host sends.

The Host knows which Bot is running. It accepts a recipient and a question from that Bot, assigns the exchange an ID, and starts a separate turn for the recipient. Both histories carry the ID. A second attempt in the same turn gets the first receipt back. The manager can use the review in its reply to me.

There is a cost to keeping the exchange small. If the specialist is busy, the manager gets a busy receipt. Queuing the question would mean deciding what to do if I cancel the task while the specialist is working. That decision belongs with the task, where REM can check whether the request is still current.

## How long should I wait?

In a follow-up [test of the manager chat](https://github.com/openonion/connectonion/issues/4154), I left the code Bot busy and asked it a question. About ten seconds later the manager said “No reply received yet.” I opened the code Bot’s history. It was empty.

The Host had waited eight seconds for a free turn and given up. Waiting another hour would have made no difference. We changed the busy reply to “Your question was not sent. Try again later.” In the test, after we freed the specialist and sent the question again, Codex answered it once.

Giving every timeout that same wording would invite duplicates. The Host can also lose track of a question after the other Bot has accepted it. In that case we direct the person to the other conversation to check what happened. The receipt tells us which advice we can give.

## Two screens, one retry

We opened the same manager chat in two WebKit windows. Both showed the busy reply. We tapped Resend in each window and let both check the latest history before either write reached the Host. We delayed one write by 1.1 seconds. Our test specialist answered “32” twice.

Both screens had checked the right history. Each had given the retry a different ID. We could have compared the questions word for word, but I might deliberately ask the same question twice. What the two windows shared was the ID of the refusal they were trying to resolve.

In the [retest](https://github.com/openonion/connectonion/issues/4157), both windows used that ID for the retry. The Host found the first attempt in the manager’s history when the second arrived. We also slowed the specialist down so the second request arrived during its turn. In that case the Host found the ID on the active turn. Each run produced one answer. These checks rely on one Host retaining the active request or its history. A crash before the history is saved remains a separate problem.
