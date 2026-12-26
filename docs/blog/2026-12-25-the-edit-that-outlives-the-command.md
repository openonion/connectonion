# The edit that outlives the command

A person films a ten-minute talk and wants the pauses gone and subtitles on. In China they would most likely do that in 剪映 (JianYing), and an agent had no way in until JianYing published a connector for agents this month.

Our plan was written from news reports. It had a command for a rough cut, one for slicing a long stream into clips, and options for the script. Then we read the connector's list of tools, and none of those were in it. There is one way to ask for an edit, and it takes a sentence. JianYing has an agent of its own that decides where to cut.

So `co jianying edit` takes a sentence too. What was left for us to design was everything around it.

An edit like this takes longer than an agent's shell is willing to wait. The work happens in the JianYing window, and it goes on after our command has gone. If the shell gives up before the answer arrives, the agent does not know whether an edit is running. Asking again could start a second one, and each one costs points.

JianYing accepts a request ID and treats a repeated one as the same request. We print that ID before we ask, because a killed command prints nothing afterwards. The conversation with JianYing needs a stable name as well. We first thought of saving it in a file, then derived it from the draft's ID, so there is no file to lose.

The part we could not improve is the price. JianYing does not say beforehand how many points an edit will take. The preview says exactly that, and leaves the agent to decide whether to go on or ask its user.

`co jianying` is experimental. If an edit does something its preview did not say, write to aaron@openonion.ai with the command and what it printed.
