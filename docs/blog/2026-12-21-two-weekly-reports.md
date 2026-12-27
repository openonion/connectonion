# Which weekly report did my phone save?

We put two tasks called “Weekly report” on the same assistant’s list. We dropped the reply to the first request. On the next read the phone could see both reports, each with its own permanent ID. It could identify neither as the one sitting in its local queue.

The tempting fix was to take the newest match. In our test that would have cleared the wrong report. Adding the assistant’s name to the comparison still left two matches. Repeating the original request worked, but cost another round trip on the connection that had just failed.

The phone already had something better. Before it could send either task it had chosen a separate request key for each. The Host kept that key to recognize retries, then left it out of the owner’s list.

Returning the key there lets a client compare it with its pending copy while it reads the list anyway. In the same experiment one row now matched. We replayed the original request as well. The test receiver still counted two deliveries in total.

That small extra field has a narrow meaning. It ties a saved task to a request. It says nothing about whether the assistant has finished the report.
