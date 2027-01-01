# When REM can retry a recording

A short recording got the same error on an expired login as it did during a service outage. The phone still had the audio. It needed to know when to try again.

We replayed the request through a local Host with four simulated responses from the speech service. Both a rate limit and an outage now tell the phone to wait and retry. A rejected login tells it to keep the recording until access returns. An invalid request stops the loop. Only the recovery code and a short description cross the connection.

In a separate run we sent a recording through the live transcription service and asked another Bot to answer the question. We dropped the acknowledgement after the Host accepted the message. Reopening the conversation showed one question and one answer. The test client could recover the answer without sending the question again.
