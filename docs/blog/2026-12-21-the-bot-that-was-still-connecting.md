# The Bot that spent a minute saying hello

We asked a Bot to say hello in an empty notebook. The message appeared almost immediately. We could leave the chat, see the onion moving in the list, and come back. By the time we got a greeting, nearly eighty seconds had gone by.

We expected the model to account for most of that wait. Then we put a clock around each call. Codex took about a fifth of a second to initialize. Its managed account refresh took almost fifty-six seconds. The model still had no question to answer.

That distinction mattered when another test ended in a workspace discovery error. Opening a fresh connection at that point was safe. Doing the same thing after the prompt had gone through could give a Bot the same job twice. We kept the four discovery attempts and split them across two processes, all before creating a thread. On a bad connection both processes can still fail.

We gave the chat a way to show that wait. In the first desktop trial the Bot was clearly refreshing its account, yet the screen kept saying it was working. Our test had attached the Bot directly to its status reporter. A real hosted tool talks through a wrapper that cuts off its updates when the owner cancels. The new status had stopped at that wrapper.

We taught the wrapper to pass through a small set of stages while the tool is active. When we asked again, we could see the connection stage, the change to processing, and finally the reply. We still waited thirty-seven seconds. At least now we can time the right part of the journey, and the owner can leave the chat without wondering whether to press Send again.
