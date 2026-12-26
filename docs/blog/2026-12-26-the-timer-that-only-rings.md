# The timer that only rings

*2026-12-26*

"57 degrees for two hours." An agent that read the recipe can set the cooker too, so `co` got `co anova`, for Anova's Wi-Fi ovens and sous vide cookers. Anova documents its interface and lets every owner make a token.

The plan was simple. The preview would show the temperature, the time and the moment the cooking ends.

Then we looked up what happens at that moment. In Anova's own forum its staff write about the oven: "The timer is for notification purposes." About the cooker: "The timer is simply a notification/alert." When two hours are up, it rings. The water stays at 57 degrees until somebody stops it. For an oven at 200 degrees in an empty flat, that matters.

So the preview has no end time. It gives the earliest moment the appliance can ring, says that the heat stays on, and names three ways to stop it. `co anova stop` needs no `--yes`.

Next we wrote a stand-in for Anova's service, checked it with Anova's published example program, and ran our command against it. The first `stop` came back with the news that the oven was still cooking. It had stopped. The report we printed had been waiting in the connection since before the command. Now only a report that arrives after Anova's answer counts.

One smaller thing: `--temp 57` is refused. Without a unit it could mean lukewarm water, and a wrong guess about food is worse than a question.

`co anova` is experimental. If your appliance answers in a way it does not understand, write to aaron@openonion.ai with the command and what you saw.
