# Which inbox has the message?

The sender sees a message ID. The other computer is asleep. Has the recipient read anything yet?

In `co agent send`, that first ID means the cloud accepted the message. On the other computer, `co agent listen --once` collects the messages it trusts. Only then can `co agent ls` show the local ID used by `co agent reply`.

The [command guide](../cli/agent.md) walks through both projects. The test delivers the same cloud row twice and checks that the local inbox still has one message.
