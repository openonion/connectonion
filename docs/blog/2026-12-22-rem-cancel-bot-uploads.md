# I picked the wrong report

I pressed Send with two reports attached. Half a second later the composer said “Sending.” The second file was still on my computer waiting to be read. Could I stop it?

We paused that read on purpose. As soon as we let it finish, both reports went straight to the Bot. A cancel button that simply hid the message would have left the Bot working on the wrong attachment.

The new Host keeps the incoming pieces in memory on one authenticated connection. Its replies say how much of the encoded batch it has received. The reader can show that progress and close the connection to stop there. A partial batch expires after a minute of inactivity.

Only a separate final request hands the files and caption to the Bot. In a loopback test, the Swift client cancelled after the first piece and the receiver saw no message. The next upload delivered one message with the original bytes.

There is a limit to that promise. Once the reader starts the final request it cannot retract it. If the reply gets lost, the reader needs to check the conversation before offering to try again.
