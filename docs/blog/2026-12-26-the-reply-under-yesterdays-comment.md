# The reply under yesterday's comment

On launch day a maker wants to hear about each new comment. The plan for `co producthunt comments` was short: ask for the newest twenty, keep those from the last hour.

We had no token, so we ran Product Hunt's own schema file as a small server and filled it with invented launches. The first run failed on every command. We had written `nodes` for the items in a list, as GitHub's API allows. Product Hunt's schema only has `edges`. That is a five minute repair with the schema at hand and a puzzling evening without it.

Then we put a trap in the invented data: a comment from forty hours ago with a reply from twelve minutes ago. "The newest twenty comments" did not contain it. The reply was new, but it stood under an old comment, on the second page. That is often the message that matters most, since somebody has come back to continue a conversation.

So the command now reads up to a hundred comments with the newest ten replies under each, sorts everything by its own time, and then applies "since one hour". It also counts. The answer holds `comments_read`, `comments_total` and `all_read`, so an agent can tell "nothing new" from "I did not see everything".

The other surprise was the word today. A launch day starts at 12:01 AM Pacific Time. In Sydney that is the evening, and a plain "today" would have shown yesterday's board for most of the working day.

The [guide](../cli/producthunt.md) has the setup.
