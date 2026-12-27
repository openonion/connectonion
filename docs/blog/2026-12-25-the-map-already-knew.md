# The map already knew

Suppose REM has no page for Mei Lin, because Mei writes from an address REM has never seen. Last week an agent needed three commands to fix that. `co rem scan people` might list the address, `co rem stub person "Mei Lin" --email …` made an empty page, and `co rem investigate` filled it.

The first and last of those already knew most of what the middle one did. So the middle one is gone as a step. `co rem investigate person "Mei Lin" --email mei@harbourlabs.example` makes the page when it is missing and fills it. Leave the address out, and the error says what is needed to recognise a person, an organisation or a project.

The same thought cleaned up the map. `scan` listed what a map would find, `map-skills` mapped skills, and `backfill topics` mapped topics. All three are kinds of mapping, and now they read that way: `co rem map people --scan`, `co rem map skills`, `co rem map topics`.

Joining commands has a cost. An option that only makes sense for one kind can now be typed beside another, and quietly ignoring it would be worse than the extra commands were. So each of those is refused before anything is read, with the line that would have worked.

An existing page is safe. The new words only describe how to recognise somebody who has no page yet. If REM finds the name, it leaves the page as it is and goes on to investigate it. We have a test for that, because the easy mistake was a second page for the same person.
