# The question that blinked

An agent wants to sign in somewhere. You open the app, read the site and the account, and move your thumb to the button. The question closes and the phone says it's no longer open. Half a second later it is back in the list.

Nobody has reported this. We found it by reading the code, then wrote a test that made it happen.

The agent's command and the program that talks to your phone are two processes. They share one small SQLite file. The second one looks at it twice a second and waits at most 0.2 seconds, because it serves everybody else on the same loop. If the file was still being written after that, it reported an empty list. The phone did what it should with an empty list and closed the question.

"I couldn't look" and "there is nothing" had become the same answer.

Now a busy file means that the last list stands. That is easy to get wrong in the other direction: a question you have just answered must not come back because an old list says so. So the list is also checked against the clock and against the answers already taken. Two tests hold the file locked and check just that.

A damaged file still gives an empty list. No answer could be saved in it, so showing the question would only invite a tap that goes nowhere.
