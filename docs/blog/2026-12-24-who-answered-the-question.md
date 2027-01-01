# Who answered the question?

The code Bot is waiting for me to approve a patch. I ask my manager Bot to check with it first. What happens if the manager sends “Looks good” through the same chat box I use?

In REM, typing in that box can answer the outstanding question. The two words carry my authority because of how they arrived. Adding the manager's name to the text would leave that authority intact.

In the test for [#4129](https://github.com/openonion/connectonion/issues/4129), the code Bot has a question open before the manager contacts it. We check that the manager gets the review back and that the original question is still there, down to its revision. The test uses a stand-in for the model so we can inspect exactly what the Host sends.

The Host knows which Bot is running. It accepts a recipient and a question from that Bot, assigns the exchange an ID, and starts a separate turn for the recipient. Both histories carry the ID. A second attempt in the same turn gets the first receipt back. The manager can use the review in its reply to me.

There is a cost to keeping the exchange small. If the specialist is busy, the manager gets a busy receipt. Queuing the question would mean deciding what to do if I cancel the task while the specialist is working. That decision belongs with the task, where REM can check whether the request is still current.
