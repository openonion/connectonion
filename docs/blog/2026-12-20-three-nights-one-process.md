# The mailbox that never got a second chance

The first clue was a night with zero accepted tasks. REM had a project to work on and chat messages to read. It stopped while asking Gmail who had written recently. The connection closed partway through a TLS exchange, before REM could prepare even one task.

The mailbox already had a rule for this situation. A failed listing should put that mailbox aside for the turn and let other work through. But the code looked for a few words in the exception's class name. The Requests library raised `SSLError`. It inherits from `ConnectionError`, yet those letters never appear in its name. Recognizing the exception by type let the rest of the queue run. Certificate verification stayed on.

We could have stopped there. The test passed, and the next question was how soon Gmail would get another chance. To find out, we gave a test notebook sixty decisions to write and a mailbox that failed only on the first night. We ran `co rem catchup --nights 3` and traced each attempt to list mail.

All three nights wrote twenty pages apiece. The mailbox got exactly one call.

A scheduled turn has an identifier that several commands can share. For a command run by hand, REM used the process ID. That was a good way to keep a failing provider quiet for the rest of a long turn. But all three simulated nights ran inside one process. The first night's decision to skip Gmail was still in force on the third.

Catchup already numbers each night to track its daily allowance. We used that same number to decide when to give a mailbox another chance. The test now sees calls on nights one, two and three. An individual page that failed still waits until its retry time, and the weekly budget still runs on real time.

The sixty pages were an accurate count. They were also the wrong measurement for the question we had. To test recovery, we had to count how often the mailbox got asked.
