# Registered is not running

`co host --background` hands your agent to macOS, so it keeps running after you close the terminal. On one Mac the command waited thirty seconds and gave up: the service was there, and no agent was.

macOS had taken the registration and put off the start. Its own notes said the job had run zero times. We had asked for it to start when registered, and macOS treats that as a wish.

So now co says it twice. First it registers the agent, then it tells macOS by name to start it. If the agent is already up, the second request changes nothing.

The person who reported this found the fix by hand, typing the second command themselves. We have tested the order of the calls, but not yet on the kind of Mac where it went wrong.
