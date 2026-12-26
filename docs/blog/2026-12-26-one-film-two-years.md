# One film, two years

*2026-12-26*

Half an hour of scrolling often ends with a film you have seen before. An agent can do better if it knows two things: what you liked, and what you have already watched. Letterboxd lets every member download their own ratings and diary, so `co film import` starts there.

The plan was to take the facts about films from TMDB. It needs a key from each user, and its terms have a part on machine learning that developers read in different ways. Wikidata has lengths, years, directors and genres too, asks for no key, and gives its data to the public domain. So `co film` uses Wikidata, and the setup became one download.

To try it we ran the program behind Wikidata's query service on our own machine and gave it nine films, next to an export that we wrote ourselves, with 300 seen ones.

Leaving out the seen films turned out to be the hard part. A film can have two years, one from the festival and one from the cinema. "Moon" can be filed as "The Moon". `co film` now compares titles without the article, the accents and the punctuation, and lets the year differ by one.

```json
{"title": "Ex Machina", "year": 2014, "minutes": 108, "on_your_watchlist": true}
```

The export had this one as 2015.

Then we broke it ourselves. We told `co film` that we had seen a film and gave it three stars, imported the same export again, and the three stars were gone. The export knew the film but had no rating, and it won. Now whatever you told `co film` stays, and an import only fills in the rest.

Wikidata has no star ratings and no mood called slow. That choice stays with the agent, which can read what you liked.

`co film` is experimental. If it suggests something you have seen, write to aaron@openonion.ai with the title and both years.
